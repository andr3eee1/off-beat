"""The optional poster: from the upload to render's command line."""

import json

import cv2
import numpy as np
import pytest
from offbeat_api import main, mock, pipeline
from people import mock_client
from test_pipeline import fake_analyze, fake_render, make_client, upload, wait_done

AUDIO = ("audio", ("a.mp3", b"ID3", "audio/mpeg"))
PHOTO = ("media", ("a.jpg", b"\xff\xd8fake", "image/jpeg"))


def image(ext):
    return cv2.imencode(ext, np.full((90, 60, 3), 120, np.uint8))[1].tobytes()


def files(name="Tour Poster.PNG", data=None):
    data = image(".png") if data is None else data
    return [AUDIO, PHOTO, ("poster", (name, data, "application/octet-stream"))]


@pytest.fixture
def rendered(monkeypatch):
    """The arguments of every render."""
    calls = []

    def render(analysis, audio, media, out_dir, tick, tags, poster, subtitles):
        calls.append({"media": media, "tags": json.loads(tags.read_text()), "poster": poster})
        return fake_render(analysis, audio, media, out_dir, tick, tags, poster)

    monkeypatch.setenv("OFFBEAT_FACES", "0")
    monkeypatch.setattr(pipeline, "analyze_track", fake_analyze)
    monkeypatch.setattr(pipeline, "render_clips", render)
    return calls


def test_poster_reaches_render_and_is_not_media(rendered, monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path)
    assert wait_done(client, upload(client, files()).json()["id"])["status"] == "done"
    [call] = rendered
    assert call["poster"].name == "poster.png"
    assert call["poster"].read_bytes() == image(".png")
    assert len(call["media"]) == 1
    assert "poster" not in json.dumps([str(m.name) for m in call["media"]] + [call["tags"]])


def test_job_without_a_poster(rendered, monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path)
    assert wait_done(client, upload(client).json()["id"])["status"] == "done"
    assert rendered[0]["poster"] is None


@pytest.mark.parametrize("ext", [".jpg", ".jpeg", ".png", ".webp"])
def test_poster_types(rendered, monkeypatch, tmp_path, ext):
    client = make_client(monkeypatch, tmp_path)
    assert upload(client, files(f"p{ext}", image(ext))).status_code == 202


@pytest.mark.parametrize(
    ("name", "data"), [("p.gif", image(".png")), ("p.png", b""), ("p.jpg", b"not an image")]
)
@pytest.mark.parametrize("mode", ["mock", "real"])
def test_bad_poster_is_422(monkeypatch, tmp_path, name, data, mode):
    client = make_client(monkeypatch, tmp_path)
    monkeypatch.setenv("OFFBEAT_PIPELINE", mode)
    if mode == "mock":
        client = mock_client()
    res = upload(client, files(name, data))
    assert res.status_code == 422
    assert "poster" in res.json()["detail"]


def test_mock_accepts_a_poster(monkeypatch):
    monkeypatch.setenv("OFFBEAT_PIPELINE", "mock")
    monkeypatch.setattr(main, "store", mock.MockStore())
    assert upload(mock_client(), files()).status_code == 202


def test_poster_survives_a_restart(rendered, monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path)
    job_id = upload(client, files()).json()["id"]
    wait_done(client, job_id)
    main._runner.pool.shutdown()  # so its state is saved
    path = tmp_path / "storage" / "jobs" / job_id / "job.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    assert state["poster"] == "input/poster.png"

    path.write_text(json.dumps({**state, "status": "rendering", "clips": [], "files": {}}))
    wait_done(make_client(monkeypatch, tmp_path), job_id)
    main._runner.pool.shutdown()
    # jobs of the tests before this one may still be rendering
    posters = [c["poster"] for c in rendered if c["poster"] and tmp_path in c["poster"].parents]
    assert len(posters) == 2 and posters[0] == posters[1]

    del state["poster"]  # a job from before posters
    path.write_text(json.dumps(state))
    make_client(monkeypatch, tmp_path)
    assert main._runner.jobs[job_id].poster is None


@pytest.mark.parametrize("poster", [None, "poster.png"])
def test_render_command(monkeypatch, tmp_path, poster):
    commands = []
    monkeypatch.setattr(pipeline, "run_stage", lambda cmd, log, tick: commands.append(cmd) or "{}")
    monkeypatch.setattr(pipeline, "uv_bin", lambda: "uv")
    path = tmp_path / poster if poster else None
    paths = [tmp_path / n for n in ("a.json", "a.mp3")]
    pipeline.render_clips(*paths, [], tmp_path / "clips", lambda: None, tmp_path / "t", path)
    assert commands[0][-2:] == (
        ["--poster", str(path)] if poster else ["--media-tags", str(tmp_path / "t")]
    )
