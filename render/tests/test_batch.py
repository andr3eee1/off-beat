import json
import shutil
import subprocess
from pathlib import Path

import pytest
from offbeat_render import batch
from offbeat_render.__main__ import main
from offbeat_render.batch import ClipJob, default_jobs, render_batch
from offbeat_render.pipeline import MAX_LEN, MIN_LEN, ClipPlan, build_command, plan_cuts

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

# 120 bpm over 60s: beats every 0.5s, downbeats every 2s
ANALYSIS = {
    "duration_sec": 60.0,
    "bpm": 120.0,
    "beats": [i * 0.5 for i in range(120)],
    "downbeats": [i * 2.0 for i in range(30)],
    "sections": [
        {"label": "intro", "start": 0.0, "end": 8.0},
        {"label": "chorus", "start": 16.0, "end": 32.0},
        {"label": "drop", "start": 32.0, "end": 48.0},
    ],
    "hook": {"start": 16.0, "end": 32.0, "confidence": 0.9},
    "drops": [32.0],
    "lyrics": [{"start": 16.2, "end": 19.0, "text": "first line"}],
    "energy_per_sec": [],
}


def test_default_jobs_gives_ten_distinct_clips():
    jobs = default_jobs(ANALYSIS)
    assert len(jobs) >= 10
    assert len({j.name for j in jobs}) == len(jobs)
    assert {j.template for j in jobs} >= {
        "pov_lyrics",
        "photo_dump",
        "drop_transition",
        "karaoke",
        "behind_the_scenes",
        "base",
    }
    base = [plan_cuts(ANALYSIS["downbeats"], **j.options) for j in jobs if j.template == "base"]
    assert len({p.start for p in base}) == len(base)
    assert all(MIN_LEN <= p.duration <= MAX_LEN for p in base)


def test_build_command_caps_threads():
    plan = ClipPlan(cuts=[0.0, 2.0, 4.0, 8.0])
    media = [Path("a.jpg")]
    cmd = build_command(plan, Path("t.wav"), media, Path("o.mp4"), threads=2)
    assert cmd[cmd.index("-threads") + 1] == "2"
    assert cmd[cmd.index("-filter_complex_threads") + 1] == "2"
    assert cmd.index("-threads") < cmd.index("o.mp4")
    plain = build_command(plan, Path("t.wav"), media, Path("o.mp4"))
    assert "-threads" not in plain and "-filter_complex_threads" not in plain


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    d = tmp_path_factory.mktemp("batch_assets")
    audio = d / "track.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=60", str(audio))
    photos = []
    for name in ["red", "green"]:
        p = d / f"{name}.png"
        _ffmpeg("-f", "lavfi", "-i", f"color=c={name}:s=1600x900", "-frames:v", "1", str(p))
        photos.append(p)
    return audio, photos


def _size(path: Path) -> str:
    return subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries"]
        + ["stream=width,height", "-of", "csv=p=0:s=x", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


SMALL_JOBS = [
    ClipJob("a_base", "base", {"start": 0.0, "target_len": 8.0}),
    ClipJob("b_photo_dump", "photo_dump", {"target_len": 8.0}),
    ClipJob("c_drop", "drop_transition", {"target_len": 8.0}),
    ClipJob("d_bad", "nope"),
]


@needs_ffmpeg
def test_render_batch_renders_in_parallel_and_reports_failures(assets, tmp_path):
    audio, photos = assets
    result = render_batch(ANALYSIS, audio, photos, tmp_path / "clips", jobs=SMALL_JOBS, workers=2)
    assert result["workers"] == 2
    assert result["rendered"] == 3 and result["failed"] == 1
    by_name = {c["name"]: c for c in result["clips"]}
    assert "unknown template" in by_name["d_bad"]["error"]
    for name in ["a_base", "b_photo_dump", "c_drop"]:
        out = Path(by_name[name]["path"])
        assert out == tmp_path / "clips" / f"{name}.mp4"
        assert _size(out) == "1080x1920"
    assert by_name["c_drop"]["template"] == "drop_transition"


@needs_ffmpeg
def test_prescale_photo_is_exact_frame_size(assets, tmp_path):
    _, photos = assets
    out = batch.prescale_photo(photos[0], tmp_path / "p.jpg")
    assert _size(out) == "1080x1920"


@needs_ffmpeg
def test_cli_batch(assets, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(batch, "default_jobs", lambda analysis: SMALL_JOBS[:2])
    audio, photos = assets
    analysis = tmp_path / "analysis.json"
    analysis.write_text(json.dumps(ANALYSIS))
    out = tmp_path / "clips"
    assert main([str(analysis), str(audio), *map(str, photos), "-o", str(out), "--batch"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["rendered"] == 2
    assert sorted(p.name for p in out.glob("*.mp4")) == ["a_base.mp4", "b_photo_dump.mp4"]
