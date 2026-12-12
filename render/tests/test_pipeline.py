import json
import shutil
import subprocess
from pathlib import Path

import pytest
from offbeat_render.__main__ import main
from offbeat_render.pipeline import FPS, HEIGHT, WIDTH, ClipPlan, plan_cuts, render_clip

MOCK = Path(__file__).resolve().parents[2] / "contracts/mocks/audio_analysis.mock.json"
ANALYSIS = json.loads(MOCK.read_text())
DOWNBEATS = ANALYSIS["downbeats"]
COLORS = {"red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255)}

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def test_plan_cuts_from_mock_are_all_downbeats():
    plan = plan_cuts(DOWNBEATS)
    assert all(t in DOWNBEATS for t in plan.cuts)
    assert plan.start == DOWNBEATS[0]
    assert 7.0 <= plan.end - plan.start <= 20.0
    assert plan.end - plan.start >= 12.0


def test_plan_cuts_snaps_start_and_respects_bars_per_cut():
    plan = plan_cuts(DOWNBEATS, start=2.0, bars_per_cut=2, target_len=7.5)
    assert plan.cuts == [2.41, 6.29, 10.16]


def test_plan_cuts_respects_max_len():
    bars = [i * 2.0 for i in range(30)]
    plan = plan_cuts(bars, target_len=60.0, max_len=20.0)
    assert plan.end - plan.start == 20.0


def test_plan_cuts_rejects_too_short():
    with pytest.raises(ValueError):
        plan_cuts([0.0, 2.0, 4.0])


def test_frames_do_not_drift():
    plan = ClipPlan(cuts=DOWNBEATS)
    for t, f in zip(plan.cuts, plan.frames, strict=True):
        assert abs(f / FPS - (t - plan.start)) <= 0.5 / FPS


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    d = tmp_path_factory.mktemp("assets")
    audio = d / "track.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=20", str(audio))
    photos = []
    for name in COLORS:
        p = d / f"{name}.png"
        # landscape on purpose: must be cropped to 9:16
        _ffmpeg("-f", "lavfi", "-i", f"color=c={name}:s=1600x900", "-frames:v", "1", str(p))
        photos.append(p)
    return audio, photos


def _probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)


def _frame_colors(path: Path) -> list[str]:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vf", "scale=1:1", "-f", "rawvideo"]
        + ["-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    ).stdout
    names = []
    for i in range(0, len(raw), 3):
        px = raw[i : i + 3]
        names.append(
            min(COLORS, key=lambda c: sum((a - b) ** 2 for a, b in zip(px, COLORS[c], strict=True)))
        )
    return names


@needs_ffmpeg
def test_render_clip_from_mock_cuts_on_downbeats(assets, tmp_path):
    audio, photos = assets
    plan = plan_cuts(DOWNBEATS)
    out = tmp_path / "clip.mp4"
    result = render_clip(plan, audio, photos, out)
    assert out.is_file()
    assert result["cuts"] == plan.cuts

    info = _probe(out)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (WIDTH, HEIGHT)
    assert video["pix_fmt"] == "yuv420p"
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert abs(float(info["format"]["duration"]) - plan.duration) < 0.1

    colors = _frame_colors(out)
    assert len(colors) == plan.total_frames
    changes = [i for i in range(1, len(colors)) if colors[i] != colors[i - 1]]
    assert changes == plan.frames[1:-1]
    for f in changes:
        t = plan.start + f / FPS
        assert min(abs(t - d) for d in DOWNBEATS) <= 0.5 / FPS


@needs_ffmpeg
def test_cli_renders_from_mock(assets, tmp_path, capsys):
    audio, photos = assets
    out = tmp_path / "cli.mp4"
    assert main([str(MOCK), str(audio), *map(str, photos), "-o", str(out), "--length", "8"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert out.is_file()
    assert result["duration_sec"] >= 7.0
