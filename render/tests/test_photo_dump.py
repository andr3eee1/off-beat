import json
import shutil
import subprocess
from pathlib import Path

import pytest
from offbeat_render.__main__ import main
from offbeat_render.pipeline import FPS
from offbeat_render.templates import photo_dump

MOCK = Path(__file__).resolve().parents[2] / "contracts/mocks/audio_analysis.mock.json"
COLORS = {"red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255)}

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

# 120 bpm: beats every 0.5s, downbeats every 2s, hook at 4.3s
ANALYSIS = {
    "duration_sec": 40.0,
    "bpm": 120.0,
    "beats": [i * 0.5 for i in range(80)],
    "downbeats": [i * 2.0 for i in range(20)],
    "sections": [],
    "hook": {"start": 4.3, "end": 20.0, "confidence": 0.9},
    "drops": [],
    "lyrics": [],
    "energy_per_sec": [],
}


def test_plan_cuts_on_every_beat_inside_downbeats():
    clip = photo_dump.plan(ANALYSIS, target_len=8.0)
    assert clip.start == 4.0
    assert clip.end == 12.0
    assert clip.start in ANALYSIS["downbeats"] and clip.end in ANALYSIS["downbeats"]
    assert clip.cuts == [4.0 + 0.5 * i for i in range(17)]


def test_plan_beats_per_photo():
    clip = photo_dump.plan(ANALYSIS, target_len=8.0, beats_per_photo=2)
    assert clip.cuts == [4.0 + 1.0 * i for i in range(9)]


def test_plan_keeps_all_downbeats_and_drops_beats_too_close():
    analysis = dict(ANALYSIS, beats=[4.02, 4.5, 5.97, 6.5, 7.0], hook={})
    clip = photo_dump.plan(analysis, target_len=8.0)
    # 4.02 and 5.97 sit within MIN_GAP_FRAMES of downbeats 4.0 / 6.0
    assert clip.cuts == [0.0, 2.0, 4.0, 4.5, 6.0, 6.5, 7.0, 8.0]
    assert min(clip.segment_frames) >= photo_dump.MIN_GAP_FRAMES


def test_plan_from_mock_falls_back_to_track_start():
    analysis = json.loads(MOCK.read_text())
    clip = photo_dump.plan(analysis)
    assert clip.start == analysis["downbeats"][0]
    beats = set(analysis["beats"]) | set(analysis["downbeats"])
    assert all(t in beats for t in clip.cuts)
    assert 7.0 <= clip.end - clip.start <= 20.0


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    d = tmp_path_factory.mktemp("photo_dump_assets")
    audio = d / "track.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=30", str(audio))
    photos = []
    for name in COLORS:
        p = d / f"{name}.png"
        _ffmpeg("-f", "lavfi", "-i", f"color=c={name}:s=1600x900", "-frames:v", "1", str(p))
        photos.append(p)
    return audio, photos


def _frame_colors(path: Path) -> list[str]:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vf", "scale=1:1", "-f", "rawvideo"]
        + ["-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    ).stdout
    return [
        min(
            COLORS,
            key=lambda c: sum((a - b) ** 2 for a, b in zip(raw[i : i + 3], COLORS[c], strict=True)),
        )
        for i in range(0, len(raw), 3)
    ]


@needs_ffmpeg
def test_render_changes_photo_on_every_beat(assets, tmp_path):
    audio, photos = assets
    out = tmp_path / "dump.mp4"
    result = photo_dump.render(ANALYSIS, audio, photos, out, target_len=12.0)
    assert result["template"] == "photo_dump"
    clip = photo_dump.plan(ANALYSIS, target_len=12.0)

    colors = _frame_colors(out)
    assert len(colors) == clip.total_frames
    changes = [i for i in range(1, len(colors)) if colors[i] != colors[i - 1]]
    assert changes == clip.frames[1:-1]
    for f in changes:
        t = clip.start + f / FPS
        assert min(abs(t - b) for b in ANALYSIS["beats"]) <= 0.5 / FPS


@needs_ffmpeg
def test_cli_photo_dump(assets, tmp_path, capsys):
    audio, photos = assets
    analysis = tmp_path / "analysis.json"
    analysis.write_text(json.dumps(ANALYSIS))
    out = tmp_path / "cli.mp4"
    argv = [str(analysis), str(audio), *map(str, photos), "-o", str(out)]
    assert main([*argv, "--template", "photo_dump", "--length", "8", "--beats-per-photo", "2"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert out.is_file()
    assert result["template"] == "photo_dump"
    assert len(result["cuts"]) == 9
