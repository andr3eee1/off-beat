"""Real pipeline with the audio and render stages replaced by fakes.

OFFBEAT_E2E=1 also runs one job through the real audio and render areas
(needs uv and ffmpeg; downloads their dependencies on first run).
"""

import io
import json
import os
import shutil
import subprocess
import time
import zipfile

import jsonschema
import pytest
from offbeat_api import brand, main, mock, pipeline
from people import admin_client

SCHEMA = json.loads(
    (mock.REPO_ROOT / "contracts" / "job_status.schema.json").read_text(encoding="utf-8")
)
TAGS_SCHEMA = json.loads(
    (mock.REPO_ROOT / "contracts" / "media_tags.schema.json").read_text(encoding="utf-8")
)
ANALYSIS = json.loads(
    (mock.REPO_ROOT / "contracts" / "mocks" / "audio_analysis.mock.json").read_text(
        encoding="utf-8"
    )
)
RENDER_TEMPLATES = ["pov_lyrics", "photo_dump", "drop_transition", "base", "base"]


def fake_analyze(audio, out, tick, lyrics=True):
    assert audio.is_file()
    tick()
    out.write_text(json.dumps(ANALYSIS), encoding="utf-8")
    return ANALYSIS


def fake_render(analysis, audio, media, out_dir, tick, tags, poster=None, subtitles=True):
    assert analysis.is_file() and audio.is_file() and all(m.is_file() for m in media)
    jsonschema.validate(json.loads(tags.read_text(encoding="utf-8")), TAGS_SCHEMA)
    tick()
    out_dir.mkdir(parents=True, exist_ok=True)
    clips = []
    for i in range(10):
        template = RENDER_TEMPLATES[i % len(RENDER_TEMPLATES)]
        path = out_dir / f"{i + 1:02d}_{template}.mp4"
        path.write_bytes(bytes([i]) * 500)
        clips.append(
            {"name": path.stem, "path": str(path), "template": template, "duration_sec": 12.0}
        )
    clips.append({"name": "11_base", "template": "base", "error": "ffmpeg failed"})
    return {"clips": clips, "rendered": 10, "failed": 1}


def make_client(monkeypatch, tmp_path):
    monkeypatch.delenv("OFFBEAT_PIPELINE", raising=False)
    monkeypatch.setattr(main, "_runner", pipeline.Pipeline(root=tmp_path / "storage"))
    return admin_client(monkeypatch, brand.Matches(tmp_path / "storage"))


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "analyze_track", fake_analyze)
    monkeypatch.setattr(pipeline, "render_clips", fake_render)
    return make_client(monkeypatch, tmp_path)


def upload(client, files=None):
    files = files or [
        ("audio", ("My Track.MP3", b"ID3fake", "audio/mpeg")),
        ("media", ("a.jpg", b"\xff\xd8fake", "image/jpeg")),
        ("media", ("b.png", b"\x89PNG", "image/png")),
    ]
    return client.post("/jobs", files=files, data={"artist_name": "Nova", "track_title": "Late"})


def wait_done(client, job_id, timeout=10.0):
    deadline = time.monotonic() + timeout
    last = -1
    while True:
        body = client.get(f"/jobs/{job_id}").json()
        jsonschema.validate(body, SCHEMA)
        assert body["progress"] >= last
        last = body["progress"]
        if body["status"] in ("done", "failed") or time.monotonic() > deadline:
            return body
        time.sleep(0.05)


def test_job_runs_end_to_end(client, tmp_path):
    res = upload(client)
    assert res.status_code == 202
    first = res.json()
    jsonschema.validate(first, SCHEMA)
    assert first["status"] in ("queued", "analyzing")

    body = wait_done(client, first["id"])
    assert body["status"] == "done", body["error"]
    assert body["progress"] == 100
    assert len(body["clips"]) == 10
    assert {c["template"] for c in body["clips"]} <= set(mock.TEMPLATES)
    assert all(c["caption"] and c["hashtags"] for c in body["clips"])
    assert "#nova" in body["clips"][0]["hashtags"]
    assert {e["clip_id"] for e in body["calendar"]} == {c["id"] for c in body["clips"]}

    inputs = tmp_path / "storage" / "jobs" / first["id"] / "input"
    assert (inputs / "track.mp3").read_bytes() == b"ID3fake"
    assert (inputs / "media_01.jpg").read_bytes() == b"\xff\xd8fake"


def test_clip_streams_with_range(client):
    body = wait_done(client, upload(client).json()["id"])
    clip = body["clips"][1]
    full = client.get(clip["url"])
    assert full.status_code == 200
    assert full.headers["content-type"] == "video/mp4"
    assert full.content == bytes([1]) * 500

    part = client.get(clip["url"], headers={"Range": "bytes=10-19"})
    assert part.status_code == 206
    assert part.headers["content-range"] == "bytes 10-19/500"
    assert client.get("/clips/job_nope_c01").status_code == 404


def test_export_has_real_clips(client):
    body = wait_done(client, upload(client).json()["id"])
    res = client.get(body["export_zip_url"])
    assert res.status_code == 200
    with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
        names = set(zf.namelist())
        copy = json.loads(zf.read("copy_and_calendar.json"))
        assert zf.read(f"{body['clips'][0]['id']}.mp4") == bytes([0]) * 500
    assert len([n for n in names if n.endswith(".mp4")]) == 10
    assert all(c["file"] for c in copy["clips"])


def test_stage_failure_marks_job_failed(monkeypatch, tmp_path):
    def broken(audio, out, tick, lyrics):
        raise pipeline.StageError("audio failed: could not decode track")

    monkeypatch.setattr(pipeline, "analyze_track", broken)
    client = make_client(monkeypatch, tmp_path)
    body = wait_done(client, upload(client).json()["id"])
    assert body["status"] == "failed"
    assert "could not decode" in body["error"]
    assert body["clips"] == []
    assert client.get(f"/jobs/{body['id']}/export").status_code == 409


def test_no_rendered_clip_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "analyze_track", fake_analyze)
    monkeypatch.setattr(
        pipeline,
        "render_clips",
        lambda *a: {"clips": [{"template": "base", "error": "no downbeats"}], "rendered": 0},
    )
    client = make_client(monkeypatch, tmp_path)
    body = wait_done(client, upload(client).json()["id"])
    assert body["status"] == "failed"
    assert "no downbeats" in body["error"]


def test_eased_progress_stays_inside_stage():
    for stage, (lo, hi, _) in pipeline.STAGES.items():
        values = [pipeline.eased(stage, t) for t in (0, 1, 10, 60, 1e6)]
        assert values == sorted(values)
        assert values[0] == lo and values[-1] < hi


@pytest.mark.skipif(os.environ.get("OFFBEAT_E2E") != "1", reason="set OFFBEAT_E2E=1")
def test_real_job_reaches_done(monkeypatch, tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "ffmpeg is needed"
    monkeypatch.setenv("OFFBEAT_LYRICS", os.environ.get("OFFBEAT_LYRICS", "0"))
    track = tmp_path / "track.wav"
    photo = tmp_path / "photo.jpg"
    # 40s of 120 bpm kicks with a hi-hat, and one test-pattern photo
    beat = "if(lt(mod(t,0.5),0.05),sin(2*PI*60*t),0)+0.2*if(lt(mod(t+0.25,0.5),0.01),random(0),0)"
    gen = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi"]
    subprocess.run([*gen, "-i", f"aevalsrc='{beat}':s=22050:d=40", str(track)], check=True)
    subprocess.run([*gen, "-i", "testsrc2=s=1080x1920", "-frames:v", "1", str(photo)], check=True)

    client = make_client(monkeypatch, tmp_path)
    files = [
        ("audio", ("track.wav", track.read_bytes(), "audio/wav")),
        ("media", ("photo.jpg", photo.read_bytes(), "image/jpeg")),
    ]
    res = upload(client, files)
    body = wait_done(client, res.json()["id"], timeout=900)
    assert body["status"] == "done", body["error"]
    # every template that renders on this machine is there (text templates need fonts)
    assert len(body["clips"]) >= 5
    assert client.get(body["clips"][0]["url"]).content[4:8] == b"ftyp"
