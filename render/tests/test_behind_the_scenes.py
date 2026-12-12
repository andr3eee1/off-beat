import json
import shutil
import subprocess
from pathlib import Path

import pytest
from offbeat_render.__main__ import main
from offbeat_render.templates import behind_the_scenes as bts

MOCK = Path(__file__).resolve().parents[2] / "contracts/mocks/audio_analysis.mock.json"
COLORS = {"red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255)}

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

# 120 bpm: beats every 0.5s, downbeats every 2s, verse starts off the grid at 9.1s
ANALYSIS = {
    "duration_sec": 40.0,
    "bpm": 120.0,
    "beats": [i * 0.5 for i in range(80)],
    "downbeats": [i * 2.0 for i in range(20)],
    "sections": [
        {"label": "intro", "start": 0.0, "end": 9.1},
        {"label": "verse", "start": 9.1, "end": 25.0},
    ],
    "hook": {"start": 25.0, "end": 35.0, "confidence": 0.9},
    "drops": [],
    "lyrics": [],
    "energy_per_sec": [],
}


def test_plan_starts_on_downbeat_before_verse_and_cuts_every_two_bars():
    clip = bts.plan(ANALYSIS, target_len=12.0)
    assert clip.cuts == [8.0, 12.0, 16.0, 20.0]
    assert all(t in ANALYSIS["downbeats"] for t in clip.cuts)


def test_plan_without_verse_uses_hook_then_track_start():
    no_verse = dict(ANALYSIS, sections=[])
    assert bts.plan(no_verse, target_len=8.0).start == 24.0
    bare = dict(no_verse, hook={})
    assert bts.plan(bare, target_len=8.0).start == 0.0


def test_plan_from_mock():
    analysis = json.loads(MOCK.read_text())
    clip = bts.plan(analysis)
    assert all(t in analysis["downbeats"] for t in clip.cuts)
    assert 7.0 <= clip.end - clip.start <= 20.0


def test_order_media_puts_videos_first_and_photos_last():
    media = [Path(p) for p in ["a.jpg", "b.png", "c.mp4", "d.jpg", "e.mov"]]
    assert bts.order_media(media) == [
        Path(p) for p in ["c.mp4", "e.mov", "a.jpg", "b.png", "d.jpg"]
    ]
    photos = [Path("a.jpg"), Path("b.jpg")]
    assert bts.order_media(photos) == photos


def test_shot_captions_follow_cut_frames():
    clip = bts.plan(ANALYSIS, target_len=12.0)
    caps = bts.shot_captions(clip, ["one", "  two  ", ""])
    assert caps == [(0, 119, "one"), (120, 239, "two"), (240, 359, "one")]
    assert bts.shot_captions(clip, [])[0][2] == bts.DEFAULT_CAPTIONS[0]


def test_overlay_enables_each_caption_on_its_shot(tmp_path):
    clip = bts.plan(ANALYSIS, target_len=12.0)
    chain = bts.overlay(clip, tmp_path, captions=["a", "b", "c"])
    for first, last, _ in bts.shot_captions(clip, ["a", "b", "c"]):
        assert f"between(n,{first},{last})" in chain
    assert (tmp_path / "label_0.txt").read_text() == bts.LABEL


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    d = tmp_path_factory.mktemp("bts_assets")
    audio = d / "track.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=40", str(audio))
    photos = []
    for name in ["red", "green"]:
        p = d / f"{name}.png"
        _ffmpeg("-f", "lavfi", "-i", f"color=c={name}:s=1600x900", "-frames:v", "1", str(p))
        photos.append(p)
    video = d / "blue.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "color=c=blue:s=720x1280:r=25:d=1.5", "-pix_fmt", "yuv420p", str(video)
    )
    return audio, [*photos, video]


def _middle_colors(path: Path) -> list[str]:
    """Nearest colour of each frame's middle band, away from the label and captions."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vf", "crop=iw:ih*0.3:0:ih*0.35,scale=1:1"]
        + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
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
def test_render_mixed_photos_and_video_cuts_on_downbeats(assets, tmp_path):
    audio, media = assets
    out = tmp_path / "bts.mp4"
    result = bts.render(ANALYSIS, audio, media, out, target_len=12.0)
    clip = bts.plan(ANALYSIS, target_len=12.0)
    assert result["template"] == "behind_the_scenes"
    assert [c["first_frame"] for c in result["captions"]] == clip.frames[:-1]

    colors = _middle_colors(out)
    assert len(colors) == clip.total_frames
    # video first (looped past its 1.5s), then the photos, cycled
    shots = [colors[f] for f in clip.frames[:-1]]
    assert shots == ["blue", "red", "green"]
    changes = [i for i in range(1, len(colors)) if colors[i] != colors[i - 1]]
    assert changes == clip.frames[1:-1]


@needs_ffmpeg
def test_cli_behind_the_scenes(assets, tmp_path, capsys):
    audio, media = assets
    analysis = tmp_path / "analysis.json"
    analysis.write_text(json.dumps(ANALYSIS))
    out = tmp_path / "cli.mp4"
    argv = [str(analysis), str(audio), *map(str, media), "-o", str(out)]
    argv += ["--template", "behind_the_scenes", "--length", "8"]
    assert main([*argv, "--caption", "studio: day 1", "--caption", "100% done"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert out.is_file()
    assert result["template"] == "behind_the_scenes"
    assert result["cuts"] == [8.0, 12.0, 16.0]
    assert [c["text"] for c in result["captions"]] == ["studio: day 1", "100% done"]
