import json
import shutil
import subprocess
from pathlib import Path

import pytest
from offbeat_render import batch
from offbeat_render.__main__ import main
from offbeat_render.pipeline import FPS, HEIGHT, WIDTH, ClipPlan
from offbeat_render.templates import karaoke
from offbeat_render.text import Cue, drawtext_line

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

# hook at 4.3s; downbeats every 2s
ANALYSIS = {
    "duration_sec": 40.0,
    "bpm": 120.0,
    "beats": [i * 0.5 for i in range(80)],
    "downbeats": [i * 2.0 for i in range(20)],
    "sections": [],
    "hook": {"start": 4.3, "end": 20.0, "confidence": 0.9},
    "drops": [],
    "lyrics": [
        {"start": 4.3, "end": 8.0, "text": "Lights go down when the bass hits hard"},
        {"start": 8.5, "end": 11.0, "text": "100% off: beat, 'quotes' too"},
    ],
    "energy_per_sec": [],
}


def test_word_starts_spread_line_by_word_length():
    starts = karaoke.word_starts(10.0, 13.0, ["a", "bb", "c"])
    # weights 2, 3, 2 over 3 seconds
    assert starts == pytest.approx([10.0, 10.0 + 6 / 7, 10.0 + 15 / 7])


def test_wrap_words_keeps_long_words_whole():
    rows = karaoke.wrap_words(["Lights", "go", "down", "supercalifragilistic", "x"], width=12)
    assert rows == [["Lights", "go"], ["down"], ["supercalifragilistic"], ["x"]]


def test_karaoke_line_frames_are_increasing_and_inside_the_cue():
    clip = ClipPlan(cuts=[4.0, 6.0, 8.0, 10.0, 12.0])
    cue = Cue(9, 119, "Lights go down when the bass hits hard", 4.3, 8.0)
    line = karaoke.karaoke_line(cue, clip)
    frames = [f for row in line.word_frames for f in row]
    assert [w for row in line.rows for w in row] == cue.text.split()
    assert frames[0] == cue.first == round(0.3 * FPS)
    assert frames == sorted(frames) and len(set(frames)) == len(frames)
    assert frames[-1] <= cue.last


def test_karaoke_line_clamps_words_before_the_clip():
    clip = ClipPlan(cuts=[6.0, 8.0, 10.0, 12.0])
    cue = Cue(0, 59, "Lights go down when the bass hits hard", 4.3, 8.0)
    frames = [f for row in karaoke.karaoke_line(cue, clip).word_frames for f in row]
    assert frames[0] == 0 and all(0 <= f <= 59 for f in frames)


def test_drawtext_line_without_box_and_with_color(tmp_path):
    f = drawtext_line("hi", tmp_path / "a.txt", 10, 40, x="90", color="yellow", box=False)
    assert "fontcolor=yellow" in f and "box=1" not in f and "x=90" in f
    assert (tmp_path / "a.txt").read_text() == "hi"


def test_default_jobs_include_karaoke():
    jobs = batch.default_jobs({**ANALYSIS, "downbeats": [i * 2.0 for i in range(30)]})
    assert "karaoke" in {j.template for j in jobs}
    assert len(jobs) >= 10


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    d = tmp_path_factory.mktemp("karaoke_assets")
    audio = d / "track.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=30", str(audio))
    photo = d / "black.png"
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:s=1600x900", "-frames:v", "1", str(photo))
    return audio, photo


def _band_yellowness(path: Path, y0: float, y1: float) -> list[int]:
    """Sum of (R + G) / 2 - B over the band [y0, y1] for every frame: 0 for white or black."""
    h = round((y1 - y0) * HEIGHT)
    y = round(y0 * HEIGHT)
    sw, sh = WIDTH // 4, h // 4
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path)]
        + ["-vf", f"crop={WIDTH}:{h}:0:{y},scale={sw}:{sh}:flags=area"]
        + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    ).stdout
    n = sw * sh * 3
    out = []
    for i in range(0, len(raw), n):
        px = raw[i : i + n]
        out.append(sum(max(0, (px[j] + px[j + 1]) // 2 - px[j + 2]) for j in range(0, n, 3)))
    return out


@needs_ffmpeg
def test_render_highlights_each_word_when_it_starts(assets, tmp_path):
    audio, photo = assets
    out = tmp_path / "karaoke.mp4"
    result = karaoke.render(ANALYSIS, audio, [photo], out, target_len=8.0)
    assert result["template"] == "karaoke"
    clip = karaoke.plan(ANALYSIS, target_len=8.0)
    lines = karaoke.karaoke_lines(ANALYSIS, clip)
    assert len(result["lyrics"]) == len(lines) == 2

    yellow = _band_yellowness(out, 0.42, 0.72)
    assert len(yellow) == clip.total_frames
    noise = 2000  # chroma bleed from compression on the white text
    for line in lines:
        assert yellow[line.first - 1] < noise  # nothing sung before the line
        starts = [f for row in line.word_frames for f in row]
        for f in starts:
            # every word adds yellow on its first frame (compare a few frames apart
            # so the encoder's ramp does not matter)
            assert yellow[min(f + 2, line.last)] > yellow[max(f - 2, line.first - 1)] + noise
        assert yellow[line.last] > yellow[starts[-1] - 2]


@needs_ffmpeg
def test_cli_karaoke(assets, tmp_path, capsys):
    audio, photo = assets
    analysis = tmp_path / "analysis.json"
    analysis.write_text(json.dumps(ANALYSIS))
    out = tmp_path / "cli.mp4"
    argv = [str(analysis), str(audio), str(photo), "-o", str(out), "--template", "karaoke"]
    assert main([*argv, "--length", "8"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert out.is_file()
    assert result["template"] == "karaoke"
    words = [w["text"] for w in result["lyrics"][1]["words"]]
    assert words == ANALYSIS["lyrics"][1]["text"].split()
