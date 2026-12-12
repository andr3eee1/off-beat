import json
import shutil
import subprocess
from pathlib import Path

import pytest
from offbeat_render.__main__ import main
from offbeat_render.pipeline import FPS
from offbeat_render.templates import drop_transition

MOCK = Path(__file__).resolve().parents[2] / "contracts/mocks/audio_analysis.mock.json"
COLORS = {"red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255)}

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

# 120 bpm: beats every 0.5s, downbeats every 2s, drop off the grid at 17.3s
ANALYSIS = {
    "duration_sec": 40.0,
    "bpm": 120.0,
    "beats": [i * 0.5 for i in range(80)],
    "downbeats": [i * 2.0 for i in range(20)],
    "sections": [],
    "hook": {"start": 4.3, "end": 20.0, "confidence": 0.9},
    "drops": [17.3],
    "lyrics": [],
    "energy_per_sec": [],
}


def test_plan_puts_drop_on_its_exact_frame():
    dp = drop_transition.plan(ANALYSIS, target_len=12.0)
    clip = dp.clip
    assert dp.drop == 17.3
    assert clip.start == 10.0 and clip.end == 22.0
    assert clip.start in ANALYSIS["downbeats"] and clip.end in ANALYSIS["downbeats"]
    assert dp.drop_frame == round((17.3 - 10.0) * FPS)
    assert dp.drop_frame in clip.frames
    # downbeats before the drop, then every beat after it
    assert clip.cuts == [10.0, 12.0, 14.0, 16.0, 17.3] + [17.5 + 0.5 * i for i in range(10)]
    assert min(clip.segment_frames) >= drop_transition.MIN_GAP_FRAMES


def test_plan_drops_downbeat_too_close_to_drop():
    analysis = dict(ANALYSIS, drops=[16.05])
    dp = drop_transition.plan(analysis, target_len=12.0)
    assert 16.05 in dp.clip.cuts
    assert 16.0 not in dp.clip.cuts
    assert min(dp.clip.segment_frames) >= drop_transition.MIN_GAP_FRAMES


def test_plan_build_length():
    dp = drop_transition.plan(ANALYSIS, target_len=12.0, build=9.0)
    assert dp.clip.start == 8.0


def test_plan_skips_drop_without_room_and_uses_drop_section():
    analysis = dict(
        ANALYSIS,
        drops=[1.0, 38.5],
        sections=[{"label": "drop", "start": 20.0, "end": 30.0}],
    )
    dp = drop_transition.plan(analysis, target_len=12.0)
    assert dp.drop == 20.0
    assert dp.clip.start <= 20.0 - drop_transition.MIN_BUILD
    assert dp.clip.end >= 20.0 + drop_transition.MIN_AFTER


def test_plan_from_mock_falls_back_to_middle_downbeat():
    analysis = json.loads(MOCK.read_text())
    dp = drop_transition.plan(analysis)
    assert dp.clip.start == analysis["downbeats"][0]
    assert dp.drop in analysis["downbeats"]
    assert dp.clip.start < dp.drop < dp.clip.end
    beats = set(analysis["beats"]) | set(analysis["downbeats"])
    assert all(t in beats for t in dp.clip.cuts)
    assert 7.0 <= dp.clip.end - dp.clip.start <= 20.0


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    d = tmp_path_factory.mktemp("drop_assets")
    audio = d / "track.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=40", str(audio))
    photos = []
    for name in COLORS:
        p = d / f"{name}.png"
        _ffmpeg("-f", "lavfi", "-i", f"color=c={name}:s=1600x900", "-frames:v", "1", str(p))
        photos.append(p)
    return audio, photos


def _frames_rgb(path: Path) -> list[tuple[int, int, int]]:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vf", "scale=1:1", "-f", "rawvideo"]
        + ["-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    ).stdout
    return [tuple(raw[i : i + 3]) for i in range(0, len(raw), 3)]


def _is_gray(rgb) -> bool:
    return max(rgb) - min(rgb) < 30


def _nearest(rgb) -> str:
    return min(COLORS, key=lambda c: sum((a - b) ** 2 for a, b in zip(rgb, COLORS[c], strict=True)))


@needs_ffmpeg
def test_render_flash_starts_on_drop_frame(assets, tmp_path):
    audio, photos = assets
    out = tmp_path / "drop.mp4"
    result = drop_transition.render(ANALYSIS, audio, photos, out, target_len=12.0)
    dp = drop_transition.plan(ANALYSIS, target_len=12.0)
    f = dp.drop_frame
    assert result["template"] == "drop_transition"
    assert result["drop"] == 17.3
    assert result["drop_frame"] == f

    frames = _frames_rgb(out)
    assert len(frames) == dp.clip.total_frames
    # build-up: grayscale and dark
    assert all(_is_gray(c) and max(c) < 200 for c in frames[:f])
    # the drop frame is the first white frame
    assert min(frames[f]) > 235
    assert not min(frames[f - 1]) > 235
    # after the flash: full colour, changing on every beat cut
    after = frames[f + drop_transition.FLASH_FRAMES :]
    assert all(not _is_gray(c) for c in after)
    names = [_nearest(c) for c in after]
    changes = [
        f + drop_transition.FLASH_FRAMES + i
        for i in range(1, len(names))
        if names[i] != names[i - 1]
    ]
    expected = [k for k in dp.clip.frames[1:-1] if k > f + drop_transition.FLASH_FRAMES]
    assert changes == expected


@needs_ffmpeg
def test_cli_drop_transition(assets, tmp_path, capsys):
    audio, photos = assets
    analysis = tmp_path / "analysis.json"
    analysis.write_text(json.dumps(ANALYSIS))
    out = tmp_path / "cli.mp4"
    argv = [str(analysis), str(audio), *map(str, photos), "-o", str(out)]
    assert main([*argv, "--template", "drop_transition", "--length", "12", "--build", "9"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert out.is_file()
    assert result["template"] == "drop_transition"
    assert result["start"] == 8.0
    assert result["drop"] == 17.3
