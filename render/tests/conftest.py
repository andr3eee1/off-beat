import json
import shutil
import subprocess
from pathlib import Path

import pytest

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def probe(path: Path) -> dict:
    """width, height, frame count and duration of a rendered clip."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-of", "json"]
        + ["-show_entries", "stream=width,height,nb_read_frames:format=duration", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    info = json.loads(out)
    s = info["streams"][0]
    return {
        "width": s["width"],
        "height": s["height"],
        "frames": int(s["nb_read_frames"]),
        "duration": float(info["format"]["duration"]),
    }


def frame_rgb(path: Path, n: int, x: float = 0.5, y: float = 0.5) -> tuple[int, int, int]:
    """Colour of one pixel (x, y as fractions) of frame `n` of a clip."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"select=eq(n\\,{n}),scale=108:192"]
        + ["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    ).stdout
    px = (round(y * 191) * 108 + round(x * 107)) * 3
    return tuple(raw[px : px + 3])


# 120 bpm over 40 s: beats every 0.5 s, downbeats every 2 s
ANALYSIS = {
    "duration_sec": 40.0,
    "bpm": 120.0,
    "beats": [i * 0.5 for i in range(80)],
    "downbeats": [i * 2.0 for i in range(20)],
    "sections": [
        {"label": "intro", "start": 0.0, "end": 8.0},
        {"label": "verse", "start": 8.0, "end": 16.0},
        {"label": "chorus", "start": 16.0, "end": 28.0},
        {"label": "drop", "start": 28.0, "end": 40.0},
    ],
    "hook": {"start": 16.0, "end": 28.0, "confidence": 0.9},
    "drops": [28.0],
    "lyrics": [
        {"start": t, "end": t + 1.8, "text": f"line {i}"}
        for i, t in enumerate([9.0, 11.0, 13.0, 17.0, 19.0, 21.0, 23.0])
    ],
    "energy_per_sec": [],
}


@pytest.fixture(scope="session")
def assets(tmp_path_factory):
    """A track, a red photo, a wide video and two member views (blue singer, green bass)."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")
    d = tmp_path_factory.mktemp("assets")
    (d / "views").mkdir()
    ff("-f", "lavfi", "-i", "sine=frequency=220:duration=40", str(d / "track.wav"))
    ff("-f", "lavfi", "-i", "color=c=red:s=1600x900", "-frames:v", "1", str(d / "photo.png"))
    ff("-f", "lavfi", "-i", "color=c=yellow:s=640x360:r=25:d=40", str(d / "wide.mp4"))
    for name, color in (("singer", "blue"), ("bass", "green")):
        ff(
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=270x480:r=25:d=40",
            str(d / f"views/{name}.mp4"),
        )
    tags = {
        "media": {
            "wide.mp4": {
                "subject": "artist",
                "lead": "singer",
                "views": {
                    "bass": {"file": "views/bass.mp4"},
                    "singer": {"file": "views/singer.mp4"},
                },
            }
        }
    }
    (d / "tags.json").write_text(json.dumps(tags))
    (d / "analysis.json").write_text(json.dumps(ANALYSIS))
    return d


def probe_image(path: Path) -> tuple[int, int]:
    """(width, height) of a picture."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-of", "csv=p=0"]
        + ["-show_entries", "stream=width,height", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    w, h = out.strip().split(",")
    return int(w), int(h)
