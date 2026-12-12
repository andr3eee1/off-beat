"""Who is in the picture, where, and where the camera cuts, in each video.

A wide (landscape) video holds more than one 9:16 crop: the singer, the bassist,
the drummer. To cut between them like a multi-camera edit, render needs to know
where the people are at each moment of the video. Faces are a good stand-in for
people, and much cheaper to find than whole bodies.

The video is decoded once at one frame per second, shrunk to `SIDE` pixels wide,
and YuNet finds the faces in every frame. Positions are fractions of the frame,
so they hold at any size render scales the video to.

The same pass finds the camera cuts (ffmpeg scdet on a small copy of every
frame). Flickering lights and flashes count as cuts too, which is what we want:
a face is only trusted (`at`) inside one scene and when it shows in at least
two samples of it, so a cut, a strobe or a one-frame false face never gets a
crop of its own. The scenes also split a long video into parts, so clips can
draw from different parts and every cut in a clip shows a new picture.

Narrow videos (already 9:16, e.g. framed by the API) have no other person to
crop on, but their faces and scenes still allow a close-up. Nothing here can
fail a render: an unreadable video, a missing model or OFFBEAT_PEOPLE=0 gives
None, and the clip keeps its centre crop.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
from bisect import bisect_right
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

YUNET = Path(__file__).parent / "models" / "face_detection_yunet_2023mar.onnx"
SIDE = 640  # frames are shrunk to this width before looking for faces
SAMPLE_FPS = 1
MIN_ASPECT = 1.2  # width / height a video needs to hold more than one 9:16 crop
MIN_SCORE = 0.7
MIN_FACE = 0.04  # face height as a share of the frame height; smaller ones are crowd
SAME_SPOT = 0.08  # faces closer than this (share of the width) are the same person
SCENE_THRESHOLD = 15.0  # scdet score (0-100) that counts as a cut; light flashes score 14-44
SEEN_PAD = 1.0  # seconds around a segment whose samples may confirm a face


@dataclass(frozen=True)
class Face:
    """One face in one sampled frame: centre and height as fractions of the frame."""

    t: float  # seconds into the video
    x: float
    y: float
    size: float


@dataclass
class People:
    """The faces and camera cuts found in one video, and the video's shape."""

    aspect: float  # width / height
    faces: list[Face]
    cuts: list[float] = field(default_factory=list)  # seconds into the video, sorted

    @property
    def wide(self) -> bool:
        """Wide enough to hold more than one 9:16 crop."""
        return self.aspect >= MIN_ASPECT

    def scene(self, t: float) -> tuple[float, float]:
        """(start, end) of the scene playing at `t`; the last one ends at infinity."""
        i = bisect_right(self.cuts, t)
        start = self.cuts[i - 1] if i > 0 else 0.0
        end = self.cuts[i] if i < len(self.cuts) else float("inf")
        return start, end

    def steady(self, a: float, b: float) -> bool:
        """No camera cut between `a` and `b`."""
        return self.scene(a) == self.scene(max(a, b - 1e-3))

    def scenes(self, length: float) -> list[tuple[float, float]]:
        """Every scene of a video `length` seconds long."""
        bounds = [0.0, *(c for c in self.cuts if 0.0 < c < length), length]
        return [(a, b) for a, b in pairwise(bounds) if b > a]

    def at(self, a: float, b: float) -> list[Face]:
        """People seen clearly from `a` to `b` seconds into the video, largest first.

        Empty when a camera cut falls inside. A person counts only when seen at
        the same spot in the scene both before and after the window's middle: a
        flicker, a flash, a false face or a cut scdet missed breaks that.
        """
        if not self.steady(a, b):
            return []
        s0, s1 = self.scene(a)
        lo, hi = max(s0, a - SEEN_PAD), min(s1, b + SEEN_PAD)
        seen = [f for f in self.faces if lo <= f.t < hi]
        groups: list[list[Face]] = []
        for f in sorted(seen, key=lambda f: -f.size):
            for g in groups:
                if abs(f.x - g[0].x) <= SAME_SPOT:
                    g.append(f)
                    break
            else:
                groups.append([f])
        middle = (a + b) / 2
        people = []
        for g in groups:
            before = any(f.t <= middle for f in g) and any(f.t >= middle for f in g)
            if not before or len({f.t for f in g}) < 2:
                continue
            # where the person is in the middle of the window
            people.append(min(g, key=lambda f: abs(f.t - middle)))
        return sorted(people, key=lambda f: -f.size)


def video_size(path: Path) -> tuple[int, int] | None:
    exe = shutil.which("ffprobe")
    if exe is None:
        return None
    cmd = [exe, "-v", "error", "-select_streams", "v:0"]
    cmd += ["-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    try:
        w, h = (int(v) for v in proc.stdout.strip().split(",")[:2])
    except ValueError:
        return None
    return (w, h) if w > 0 and h > 0 else None


def _frames(path: Path, width: int, height: int) -> tuple[np.ndarray, list[float]]:
    """Frames at SAMPLE_FPS as an (n, h, w, 3) BGR array, and the camera cut times."""
    with tempfile.TemporaryDirectory(prefix="offbeat_scenes_") as tmp:
        log_file = Path(tmp) / "cuts.txt"
        # quoted in the filter graph, so ':' is fine; '\' is not
        target = str(log_file).replace("\\", "/")
        graph = (
            f"[0:v]split[a][b];"
            f"[a]scale=160:-2,scdet=threshold={SCENE_THRESHOLD},"
            f"metadata=mode=print:key=lavfi.scd.time:file='{target}',nullsink;"
            f"[b]fps={SAMPLE_FPS},scale={width}:{height}[o]"
        )
        cmd = [shutil.which("ffmpeg") or "ffmpeg", "-v", "error"]
        # the frames only feed a face detector: skip the costly parts of decoding
        cmd += ["-skip_loop_filter", "all", "-flags2", "fast", "-i", str(path)]
        cmd += ["-filter_complex", graph, "-map", "[o]", "-an"]
        cmd += ["-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
        raw = subprocess.run(cmd, capture_output=True, check=True).stdout
        text = log_file.read_text() if log_file.exists() else ""
    cuts = sorted({round(float(v), 3) for v in re.findall(r"lavfi\.scd\.time=([\d.]+)", text)})
    n = len(raw) // (width * height * 3)
    frames = np.frombuffer(raw[: n * width * height * 3], np.uint8).reshape(n, height, width, 3)
    return frames, cuts


def scan(path: Path) -> People | None:
    """Faces and camera cuts in a video, or None when they cannot be found."""
    if os.environ.get("OFFBEAT_PEOPLE", "1") == "0" or not YUNET.exists():
        return None
    size = video_size(Path(path))
    if size is None:
        return None
    aspect = size[0] / size[1]
    # the long side shrunk to SIDE, even sizes for the scaler
    scale = SIDE / max(size)
    width = max(2, round(size[0] * scale / 2) * 2)
    height = max(2, round(size[1] * scale / 2) * 2)
    try:
        import cv2

        frames, cuts = _frames(Path(path), width, height)
        finder = cv2.FaceDetectorYN.create(str(YUNET), "", (width, height), MIN_SCORE)
    except Exception as e:  # noqa: BLE001 - people are a bonus, never a failure
        log.warning("no people for %s: %s", path, e)
        return None
    faces = []
    for k, frame in enumerate(frames):
        _, rows = finder.detect(frame)
        for row in rows if rows is not None else []:
            x, y, w, h = (float(v) for v in row[:4])
            if h / height < MIN_FACE:
                continue
            faces.append(
                Face(
                    t=k / SAMPLE_FPS,
                    x=round((x + w / 2) / width, 4),
                    y=round((y + h / 2) / height, 4),
                    size=round(h / height, 4),
                )
            )
    return People(aspect=aspect, faces=faces, cuts=cuts)
