"""Who is in the picture, and where, in each wide video.

A wide (landscape) video holds more than one 9:16 crop: the singer, the bassist,
the drummer. To cut between them like a multi-camera edit, render needs to know
where the people are at each moment of the video. Faces are a good stand-in for
people, and much cheaper to find than whole bodies.

The video is decoded once at one frame per second, shrunk to `SIDE` pixels wide,
and YuNet finds the faces in every frame. Positions are fractions of the frame,
so they hold at any size render scales the video to.

Narrow videos (already 9:16, e.g. framed by the API) are skipped: there is no
other crop in them. Nothing here can fail a render: an unreadable video, a
missing model or OFFBEAT_PEOPLE=0 gives None, and the clip keeps its centre crop.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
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


@dataclass(frozen=True)
class Face:
    """One face in one sampled frame: centre and height as fractions of the frame."""

    t: float  # seconds into the video
    x: float
    y: float
    size: float


@dataclass
class People:
    """The faces found in one video, and the video's shape."""

    aspect: float  # width / height
    faces: list[Face]

    def at(self, t: float) -> list[Face]:
        """Faces in the sampled frame nearest to `t`, largest first, one per person."""
        if not self.faces:
            return []
        near = min(self.faces, key=lambda f: abs(f.t - t)).t
        if abs(near - t) > 1.5 / SAMPLE_FPS:
            return []
        found = sorted((f for f in self.faces if f.t == near), key=lambda f: -f.size)
        kept: list[Face] = []
        for f in found:
            if all(abs(f.x - k.x) > SAME_SPOT for k in kept):
                kept.append(f)
        return kept


def _size(path: Path) -> tuple[int, int] | None:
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


def _frames(path: Path, width: int, height: int) -> np.ndarray:
    """Frames at SAMPLE_FPS, SIDE pixels wide, as an (n, h, w, 3) BGR array."""
    cmd = [shutil.which("ffmpeg") or "ffmpeg", "-v", "error"]
    # the frames only feed a face detector: skip the costly parts of decoding
    cmd += ["-skip_loop_filter", "all", "-flags2", "fast", "-i", str(path)]
    cmd += ["-vf", f"fps={SAMPLE_FPS},scale={width}:{height}", "-an"]
    cmd += ["-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = len(raw) // (width * height * 3)
    return np.frombuffer(raw[: n * width * height * 3], np.uint8).reshape(n, height, width, 3)


def scan(path: Path) -> People | None:
    """Faces in a wide video, or None for a narrow video or when they cannot be found."""
    if os.environ.get("OFFBEAT_PEOPLE", "1") == "0" or not YUNET.exists():
        return None
    size = _size(Path(path))
    if size is None or size[0] / size[1] < MIN_ASPECT:
        return None
    aspect = size[0] / size[1]
    width = SIDE
    height = round(SIDE / aspect / 2) * 2
    try:
        import cv2

        frames = _frames(Path(path), width, height)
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
    return People(aspect=aspect, faces=faces)
