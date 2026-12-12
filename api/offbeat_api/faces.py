"""Keep the artist's face inside the 9:16 clips.

Render crops photos and videos around the middle of the frame, which cuts off a
face near the edge. Here those uploads are cropped to 9:16 before render sees
them, so render's own crop has nothing left to remove. The crop starts in the
middle and moves only as far as it must to have the whole face in the picture.

1. YuNet finds the faces in each photo, and in frames sampled from each video.
2. When a picture has several faces, SFace compares them across all uploads: the
   person in the most uploads is the artist. Otherwise the largest face wins.
3. Photos are cropped once. In videos the crop stays still if one position keeps
   the face in the picture all the time, and follows the artist smoothly if not.

Uploads where the middle crop already shows the whole face are left alone.
Nothing here can fail a job: with no face, an unreadable file or a timeout the
original upload is used, so render falls back to its centre crop.

YuNet is in `models/`. SFace (37 MB) is downloaded on the first upload that needs
it; to fetch it ahead of a demo: `uv run python -m offbeat_api.faces`.

Settings (env):
- OFFBEAT_FACES: "0" turns this off.
- STORAGE_DIR: SFace is saved under `models/` in it.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

WIDTH, HEIGHT = 1080, 1920
ASPECT = WIDTH / HEIGHT
# room to keep around the face, as a share of the crop
MARGIN_X = 0.08
MARGIN_TOP = 0.1
MARGIN_BOTTOM = 0.25  # render writes its captions there
IMAGE_EXTS = {".jpg", ".jpeg", ".png"}

DETECT_SIDE = 960  # pictures are shrunk to this before looking for faces
MIN_SCORE = 0.8
MIN_FACE = 0.03  # of the picture's shorter side; smaller ones are passers-by
SAME_PERSON = 0.363  # SFace's own cosine threshold

VIDEO_SEC = 20.0  # render plays each video from its start, and a clip is at most 20 s
VIDEO_FPS = 30
SAMPLE_SEC = 0.25
MIN_SEEN = 0.2  # share of sampled frames that must show the artist
SMOOTH_SEC = 0.6
WORKERS = 3  # uploads handled at once; the audio analysis needs the CPU too
WAIT_SEC = 30.0  # how long render waits for framing once the audio is analysed

YUNET = Path(__file__).parent / "models" / "face_detection_yunet_2023mar.onnx"
SFACE_URL = (
    "https://media.githubusercontent.com/media/opencv/opencv_zoo/"
    "48b10fa505aeb51fbd127fc60a5c660040e823b7/"
    "models/face_recognition_sface/face_recognition_sface_2021dec.onnx"
)
SFACE_SHA256 = "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"


@dataclass
class Face:
    """Centre and size as fractions of the picture; `print` identifies the person."""

    x: float
    y: float
    w: float
    h: float
    print: np.ndarray | None = None

    @property
    def area(self) -> float:
        return self.w * self.h


@dataclass
class Shot:
    """The faces at one moment of an upload (a photo has a single shot)."""

    sec: float
    faces: list[Face]


@dataclass
class Upload:
    width: int
    height: int
    shots: list[Shot]


# -- finding faces -------------------------------------------------------------


def sface_path() -> Path:
    from .pipeline import storage_dir

    return storage_dir() / "models" / "face_recognition_sface_2021dec.onnx"


_sface_lock = threading.Lock()


def fetch_sface() -> Path:
    with _sface_lock:
        path = sface_path()
        return path if path.is_file() else download_sface(path)


def download_sface(path: Path) -> Path:
    with urllib.request.urlopen(SFACE_URL, timeout=10) as res:
        data = res.read()
    if hashlib.sha256(data).hexdigest() != SFACE_SHA256:
        raise RuntimeError("face recognition model: checksum does not match")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path


class Finder:
    """YuNet plus, when there is someone to tell apart, SFace."""

    def __init__(self) -> None:
        self.detector = cv2.FaceDetectorYN.create(str(YUNET), "", (320, 320), MIN_SCORE)
        self.recognizer = None
        self.can_recognize = True

    def prints(self, image: np.ndarray, rows: np.ndarray) -> list[np.ndarray | None]:
        if self.can_recognize and self.recognizer is None:
            try:
                self.recognizer = cv2.FaceRecognizerSF.create(str(fetch_sface()), "")
            except Exception as e:  # offline: the largest face is used instead
                log.warning("no face recognition, using the largest face: %s", e)
                self.can_recognize = False
        if self.recognizer is None:
            return [None] * len(rows)
        out = []
        for row in rows:
            v = self.recognizer.feature(self.recognizer.alignCrop(image, row)).flatten()
            out.append(v / max(float(np.linalg.norm(v)), 1e-8))
        return out

    def faces(self, image: np.ndarray) -> list[Face]:
        scale = min(1.0, DETECT_SIDE / max(image.shape[:2]))
        if scale < 1:
            image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        h, w = image.shape[:2]
        self.detector.setInputSize((w, h))
        _, rows = self.detector.detect(image)
        if rows is None:
            return []
        rows = rows[np.minimum(rows[:, 2], rows[:, 3]) >= MIN_FACE * min(w, h)]
        return [
            Face(
                x=float((r[0] + r[2] / 2) / w),
                y=float((r[1] + r[3] / 2) / h),
                w=float(r[2] / w),
                h=float(r[3] / h),
                print=p,
            )
            for r, p in zip(rows, self.prints(image, rows), strict=True)
        ]


def is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTS


def read_image(path: Path) -> np.ndarray | None:
    """Decode a photo, turned upright. Goes through bytes so any file name works."""
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if len(data) else None


def scan(path: Path, finder: Finder) -> Upload | None:
    """Look for faces in a photo or in the part of a video that render uses."""
    if is_image(path):
        image = read_image(path)
        if image is None:
            return None
        h, w = image.shape[:2]
        return Upload(w, h, [Shot(0.0, finder.faces(image))])

    video = cv2.VideoCapture(str(path))
    try:
        fps = video.get(cv2.CAP_PROP_FPS)
        fps = fps if 1 <= fps <= 240 else 30.0
        step = max(1, round(fps * SAMPLE_SEC))
        size, shots, n = None, [], 0
        while n / fps < VIDEO_SEC and video.grab():
            if n % step == 0:
                ok, image = video.retrieve()
                if ok:
                    size = image.shape[:2]
                    shots.append(Shot(n / fps, finder.faces(image)))
            n += 1
    finally:
        video.release()
    return Upload(size[1], size[0], shots) if size else None


# -- choosing the artist ---------------------------------------------------------


def find_artist(uploads: list[Upload]) -> np.ndarray | None:
    """Average print of the person in the most uploads, or None if nobody repeats."""
    people: list[dict] = []
    for i, upload in enumerate(uploads):
        for face in (f for shot in upload.shots for f in shot.faces):
            if face.print is None:
                continue
            best = max(people, key=lambda p: float(unit(p["sum"]) @ face.print), default=None)
            if best is None or float(unit(best["sum"]) @ face.print) < SAME_PERSON:
                best = {"sum": np.zeros_like(face.print), "seen": set(), "area": 0.0}
                people.append(best)
            best["sum"] = best["sum"] + face.print
            best["seen"].add(i)
            best["area"] += face.area / len(upload.shots)
    if not people:
        return None
    artist = max(people, key=lambda p: (len(p["seen"]), p["area"]))
    return unit(artist["sum"]) if len(artist["seen"]) > 1 else None


def unit(v: np.ndarray) -> np.ndarray:
    return v / max(float(np.linalg.norm(v)), 1e-8)


def artist_track(upload: Upload, artist: np.ndarray | None) -> list[tuple[float, Face]]:
    """(seconds, face) of the artist in each shot that shows them.

    If the artist is nowhere in this upload, the largest faces are followed.
    """
    if artist is not None:
        track = []
        for shot in upload.shots:
            known = [f for f in shot.faces if f.print is not None]
            face = max(known, key=lambda f: float(f.print @ artist), default=None)
            if face is not None and float(face.print @ artist) >= SAME_PERSON:
                track.append((shot.sec, face))
        if len(track) >= max(1, MIN_SEEN * len(upload.shots)):
            return track
    biggest = [(s.sec, max(s.faces, key=lambda f: f.area)) for s in upload.shots if s.faces]
    if len(biggest) < max(1, MIN_SEEN * len(upload.shots)):
        return []
    return biggest


# -- cropping --------------------------------------------------------------------


def crop_size(width: int, height: int) -> tuple[int, int]:
    """Largest 9:16 box inside the picture."""
    if width / height > ASPECT:
        return max(1, round(height * ASPECT)), height
    return width, min(height, max(1, round(width / ASPECT)))


def allowed(center: float, size: float, crop: int, full: int, before: float, after: float):
    """Lowest and highest crop offset (pixels) that keep the face and its margins inside."""
    low = (center + size / 2) * full + after * crop - crop
    high = (center - size / 2) * full - before * crop
    if low > high:  # face and margins do not fit: share the space
        low = high = (low + high) / 2
    return min(max(low, 0), full - crop), min(max(high, 0), full - crop)


def median3(values: np.ndarray) -> np.ndarray:
    """Drop single wrong values."""
    padded = np.pad(values, 1, mode="edge")
    return np.median([padded[:-2], padded[1:-1], padded[2:]], axis=0)


def offsets(times: np.ndarray, ranges, hard, middle: float) -> np.ndarray:
    """Crop offset at each time: one value for all if possible, else a smooth path.

    Always as close to `middle`, render's own crop, as the face allows. `ranges`
    keep the face and its margins inside; smoothing may use up the margins, but
    never leaves `hard`, the ranges for the face alone.
    """
    lows, highs = (np.array(v, dtype=float) for v in zip(*ranges, strict=True))
    # percentiles: a couple of wrong detections should not start a camera move
    low, high = np.percentile(lows, 95), np.percentile(highs, 5)
    if low <= high:
        return np.full(len(lows), np.clip(middle, low, high))
    values = median3(np.clip(middle, lows, highs))
    weights = np.exp(-0.5 * ((times[:, None] - times[None, :]) / SMOOTH_SEC) ** 2)
    values = weights @ values / weights.sum(axis=1)
    lows, highs = (median3(np.array(v, dtype=float)) for v in zip(*hard, strict=True))
    return np.clip(values, lows, highs)


def plan_crop(track: list[tuple[float, Face]], width: int, height: int):
    """(times, left, top) of the 9:16 box, or None if the middle crop is fine."""
    w, h = crop_size(width, height)
    times = np.array([sec for sec, _ in track])
    xs = [allowed(f.x, f.w, w, width, MARGIN_X, MARGIN_X) for _, f in track]
    ys = [allowed(f.y, f.h, h, height, MARGIN_TOP, MARGIN_BOTTOM) for _, f in track]
    hard_xs = [allowed(f.x, f.w, w, width, 0, 0) for _, f in track]
    hard_ys = [allowed(f.y, f.h, h, height, 0, 0) for _, f in track]
    left = offsets(times, xs, hard_xs, (width - w) / 2)
    top = offsets(times, ys, hard_ys, (height - h) / 2)
    moved = np.abs(left - (width - w) / 2).max() + np.abs(top - (height - h) / 2).max()
    return (times, left, top) if moved >= 2 else None


def crop_photo(path: Path, out: Path, left: float, top: float) -> Path:
    image = read_image(path)
    height, width = image.shape[:2]
    w, h = crop_size(width, height)
    left, top = round(left), round(top)
    image = image[top : top + h, left : left + w]
    how = cv2.INTER_AREA if h > HEIGHT else cv2.INTER_CUBIC
    image = cv2.resize(image, (WIDTH, HEIGHT), interpolation=how)
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise RuntimeError(f"cannot write {out.name}")
    out = out.with_suffix(".jpg")
    data.tofile(out)
    return out


def path_expr(times: np.ndarray, pixels: np.ndarray) -> str:
    """ffmpeg expression for a straight line between the points, constant outside them."""
    terms = [f"{pixels[0]:.2f}"]
    for i in range(1, len(pixels)):
        delta = pixels[i] - pixels[i - 1]
        if abs(delta) >= 0.01:
            span = times[i] - times[i - 1]
            terms.append(f"({delta:.2f})*clip((t-{times[i - 1]:.3f})/{span:.3f},0,1)")
    return "+".join(terms)


def crop_video(path: Path, out: Path, plan, width: int, height: int) -> Path:
    # scale first: the crop then moves in output pixels, which looks smoother
    scale = HEIGHT / crop_size(width, height)[1]
    times, left, top = plan[0], plan[1] * scale, plan[2] * scale
    size_w = max(WIDTH, 2 * round(width * scale / 2))
    size_h = max(HEIGHT, 2 * round(height * scale / 2))
    filters = (
        f"fps={VIDEO_FPS},scale={size_w}:{size_h},"
        f"crop={WIDTH}:{HEIGHT}:x='{path_expr(times, left)}':y='{path_expr(times, top)}',"
        "setsar=1,format=yuv420p"
    )
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")
    out = out.with_suffix(".mp4")
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
    cmd += ["-t", str(VIDEO_SEC), "-i", str(path), "-vf", filters, "-an"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip()[-300:]}")
    return out


# -- all uploads of a job --------------------------------------------------------


def frame_media(
    media: list[Path], out_dir: Path, make_finder: Callable[[], Finder] = Finder
) -> list[Path]:
    """The same list, with each upload replaced by its 9:16 version where needed."""
    local = threading.local()  # OpenCV's models are not safe to share between threads

    def look(path: Path) -> Upload | None:
        try:
            if not hasattr(local, "finder"):
                local.finder = make_finder()
            return scan(path, local.finder)
        except Exception as e:
            log.warning("no face search in %s: %s", path.name, e)
            return None

    def crop(path: Path, upload: Upload | None) -> Path:
        track = artist_track(upload, artist) if upload else []
        plan = plan_crop(track, upload.width, upload.height) if track else None
        if plan is None:
            return path
        try:
            if is_image(path):
                return crop_photo(path, out_dir / path.name, plan[1][0], plan[2][0])
            return crop_video(path, out_dir / path.name, plan, upload.width, upload.height)
        except Exception as e:
            log.warning("could not keep the face in frame in %s: %s", path.name, e)
            return path

    out_dir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="faces") as pool:
        uploads = list(pool.map(look, media))
        artist = find_artist([u for u in uploads if u])
        return list(pool.map(crop, media, uploads))


class Framing:
    """Framing that runs in the background until `result` is asked for."""

    def __init__(self, media: list[Path], future: Future | None) -> None:
        self.media = media
        self.future = future

    def result(self, tick: Callable[[], None] = lambda: None, wait: float = WAIT_SEC) -> list[Path]:
        if self.future is None:
            return self.media
        deadline = time.monotonic() + wait
        while not self.future.done():
            if time.monotonic() > deadline:
                log.warning("framing faces took too long, using the original uploads")
                return self.media
            tick()
            time.sleep(0.1)
        if error := self.future.exception():
            log.warning("framing faces failed, using the original uploads: %s", error)
            return self.media
        return self.future.result()


def start(media: list[Path], out_dir: Path) -> Framing:
    if os.environ.get("OFFBEAT_FACES", "1") == "0":
        return Framing(media, None)
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="faces")
    future = pool.submit(frame_media, media, out_dir)
    pool.shutdown(wait=False)
    return Framing(media, future)


if __name__ == "__main__":
    print(fetch_sface())
