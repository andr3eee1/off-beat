import json
import shutil
import subprocess
from pathlib import Path

import pytest
from offbeat_render.__main__ import main
from offbeat_render.pipeline import FPS, HEIGHT, WIDTH, ClipPlan
from offbeat_render.templates import pov_lyrics
from offbeat_render.text import Cue, lyric_cues

MOCK = Path(__file__).resolve().parents[2] / "contracts/mocks/audio_analysis.mock.json"

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

# hook at 4.3s; downbeats every 2s; lines do not start on downbeats on purpose
ANALYSIS = {
    "duration_sec": 40.0,
    "bpm": 120.0,
    "beats": [i * 0.5 for i in range(80)],
    "downbeats": [i * 2.0 for i in range(20)],
    "sections": [],
    "hook": {"start": 4.3, "end": 20.0, "confidence": 0.9},
    "drops": [],
    "lyrics": [
        {"start": 1.0, "end": 3.0, "text": "before the hook"},
        {"start": 4.3, "end": 6.9, "text": "Lights go down when the bass hits hard"},
        {"start": 7.5, "end": 9.5, "text": "100% off: beat, 'quotes' too"},
    ],
    "energy_per_sec": [],
}


def test_plan_starts_on_downbeat_before_first_hook_line():
    clip = pov_lyrics.plan(ANALYSIS, target_len=8.0)
    assert clip.start == 4.0
    assert all(t in ANALYSIS["downbeats"] for t in clip.cuts)
    assert 7.0 <= clip.end - clip.start <= 20.0


def test_plan_falls_back_when_hook_has_no_downbeats():
    analysis = json.loads(MOCK.read_text())
    clip = pov_lyrics.plan(analysis)
    assert clip.start == analysis["downbeats"][0]


def test_lyric_cues_are_timed_to_lyrics_and_clipped():
    clip = ClipPlan(cuts=[4.0, 6.0, 8.0, 10.0, 12.0])
    cues = lyric_cues(ANALYSIS["lyrics"], clip)
    assert cues == [
        Cue(round(0.3 * FPS), round(2.9 * FPS) - 1, "Lights go down when the bass hits hard"),
        Cue(round(3.5 * FPS), round(5.5 * FPS) - 1, "100% off: beat, 'quotes' too"),
    ]


def test_lyric_cues_trim_overlaps():
    clip = ClipPlan(cuts=[0.0, 4.0, 8.0])
    lyrics = [{"start": 0.0, "end": 3.0, "text": "a"}, {"start": 2.0, "end": 4.0, "text": "b"}]
    assert lyric_cues(lyrics, clip) == [Cue(0, 59, "a"), Cue(60, 119, "b")]


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    d = tmp_path_factory.mktemp("pov_assets")
    audio = d / "track.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=30", str(audio))
    photo = d / "black.png"
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:s=1600x900", "-frames:v", "1", str(photo))
    return audio, photo


def _band_brightness(path: Path, y0: float, y1: float) -> list[int]:
    """Max luma of the band [y0, y1] (fractions of height) for every frame."""
    h = round((y1 - y0) * HEIGHT)
    y = round(y0 * HEIGHT)
    sw, sh = WIDTH // 10, h // 10
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path)]
        + ["-vf", f"crop={WIDTH}:{h}:0:{y},scale={sw}:{sh}:flags=area"]
        + ["-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True,
        check=True,
    ).stdout
    n = sw * sh
    return [max(raw[i : i + n]) for i in range(0, len(raw), n)]


@needs_ffmpeg
def test_render_shows_each_lyric_on_its_frames(assets, tmp_path):
    audio, photo = assets
    out = tmp_path / "pov.mp4"
    result = pov_lyrics.render(ANALYSIS, audio, [photo], out, target_len=8.0)
    assert result["template"] == "pov_lyrics"
    clip = pov_lyrics.plan(ANALYSIS, target_len=8.0)
    cues = lyric_cues(ANALYSIS["lyrics"], clip)

    lyric = _band_brightness(out, 0.50, 0.74)
    assert len(lyric) == clip.total_frames
    on = [v > 128 for v in lyric]
    expected = [any(c.first <= f <= c.last for c in cues) for f in range(clip.total_frames)]
    assert on == expected

    # first visible frame of each line is the lyric start
    for c, line in zip(cues, ANALYSIS["lyrics"][1:], strict=True):
        assert abs(clip.start + c.first / FPS - line["start"]) <= 0.5 / FPS

    pov = _band_brightness(out, 0.08, 0.20)
    assert all(v > 128 for v in pov)


@needs_ffmpeg
def test_cli_pov_lyrics(assets, tmp_path, capsys):
    audio, photo = assets
    analysis = tmp_path / "analysis.json"
    analysis.write_text(json.dumps(ANALYSIS))
    out = tmp_path / "cli.mp4"
    argv = [str(analysis), str(audio), str(photo), "-o", str(out), "--template", "pov_lyrics"]
    assert main([*argv, "--length", "8", "--pov", "POV: you hear it live"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert out.is_file()
    assert result["template"] == "pov_lyrics"
    assert len(result["lyrics"]) == 2
