"""Find the faces in the uploads, tell who the artist is and keep them in the picture.

Render shows 9:16 clips, and a plain middle crop cuts off a face near the edge.

1. YuNet finds the faces in each photo, and in frames sampled from each video.
2. When a picture has several faces, SFace compares them across all uploads: the
   person in the most uploads is the artist. Otherwise the largest face wins.
3. Photos are cropped to 9:16 here. The crop starts in the middle and moves only as
   far as it must to have the whole face in the picture. Videos: see views.py.

framing.py runs this for the uploads of a job.

YuNet is in `models/`. SFace (37 MB) is downloaded on the first upload that needs
it; to fetch it ahead of a demo: `uv run python -m offbeat_api.faces`.

Settings (env):
- STORAGE_DIR: SFace is saved under `models/` in it.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

WIDTH, HEIGHT = 1080, 1920
ASPECT = WIDTH / HEIGHT
# room to keep around the face, as a share of the crop
MARGIN_X = 0.18  # render zooms into the middle, so a face near the side would go
MARGIN_TOP = 0.1
MARGIN_BOTTOM = 0.25  # render writes its captions there
IMAGE_EXTS = {".jpg", ".jpeg", ".png"}

DETECT_SIDE = 960  # photos are shrunk to this before looking for faces
VIDEO_SIDE = 640  # the same for video frames, where there are many to check
MIN_SCORE = 0.8
MIN_FACE = 0.03  # of the picture's shorter side; smaller ones are passers-by
CROWD = 8  # faces; among more than this, two strangers easily look alike
AUDIENCE = 3  # faces; this many people without the artist are the audience
CROWD_TIME = 1 / 3  # share of a video; with crowds for this long it shows the audience,
ALONE_TIME = 0.1  # if one person alone is there for no more than this
BACKGROUND = 0.6  # faces smaller than this share of the largest one stand behind it
MIN_FRAME = 0.09  # of the crop's width; nobody sees who a smaller face is
SAME_PERSON = 0.363  # SFace's own cosine threshold

SAMPLE_SEC = 0.25  # how often a video is searched
RECOGNIZE_EVERY = 4  # looks; comparing a face takes longer than finding it
MAX_RECOGNIZED = 6  # faces compared in one frame, the largest first: not a whole crowd
SCENE_THRESHOLD = 15.0  # ffmpeg scdet score (0-100) that counts as a camera cut
MIN_SEEN = 0.2  # share of sampled frames that must show the artist
SMOOTH_SEC = 0.35

CUTS_FILE = "cuts.txt"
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
    cuts: list[float] = field(default_factory=list)  # camera cuts, seconds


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

    def faces(self, image: np.ndarray, recognize: Callable[[int], bool] | None = None):
        """The faces in a picture, largest first. `recognize` gets how many there are and
        says whether to make prints of them; without it, it always does."""
        scale = min(1.0, DETECT_SIDE / max(image.shape[:2]))
        if scale < 1:
            image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        h, w = image.shape[:2]
        self.detector.setInputSize((w, h))
        _, rows = self.detector.detect(image)
        if rows is None:
            return []
        rows = rows[np.minimum(rows[:, 2], rows[:, 3]) >= MIN_FACE * min(w, h)]
        rows = rows[np.argsort(-rows[:, 2] * rows[:, 3])]
        prints: list[np.ndarray | None] = [None] * len(rows)
        if recognize is None or recognize(len(rows)):
            known = self.prints(image, rows[:MAX_RECOGNIZED] if recognize else rows)
            prints[: len(known)] = known
        return [
            Face(
                x=float((r[0] + r[2] / 2) / w),
                y=float((r[1] + r[3] / 2) / h),
                w=float(r[2] / w),
                h=float(r[3] / h),
                print=p,
            )
            for r, p in zip(rows, prints, strict=True)
        ]


def is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTS


def read_image(path: Path) -> np.ndarray | None:
    """Decode a photo, turned upright. Goes through bytes so any file name works."""
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if len(data) else None


class Stopped(Exception):
    """The job no longer waits for this."""


def scan(path: Path, finder: Finder, stop: threading.Event | None = None) -> Upload | None:
    """Look for faces in a photo, or all through a video."""
    if is_image(path):
        image = read_image(path)
        if image is None:
            return None
        h, w = image.shape[:2]
        return Upload(w, h, [Shot(0.0, finder.faces(image))])

    size = video_size(path)
    if size is None:
        return None
    with tempfile.TemporaryDirectory(prefix="offbeat_cuts_") as tmp:
        shots: list[Shot] = []

        def due(count: int) -> bool:
            """Who is it? Asked every second, and when somebody comes or goes."""
            last = len(shots[-1].faces) if shots else 0
            return len(shots) % RECOGNIZE_EVERY == 0 or count != last

        for sec, image in sample_frames(path, *size, Path(tmp)):
            if stop is not None and stop.is_set():
                raise Stopped
            shots.append(Shot(sec, finder.faces(image, due)))
        return Upload(*size, shots, read_cuts(Path(tmp)))


def video_size(path: Path) -> tuple[int, int] | None:
    """(width, height) as shown, with phone rotation applied."""
    video = cv2.VideoCapture(str(path))
    try:
        ok, image = video.read()
    finally:
        video.release()
    return (image.shape[1], image.shape[0]) if ok else None


def sample_frames(
    path: Path, width: int, height: int, tmp: Path
) -> Iterator[tuple[float, np.ndarray]]:
    """(seconds, small frame) every SAMPLE_SEC; the camera cuts are left in `tmp`.

    ffmpeg shrinks the frames, which is much faster than copying full-size ones here.
    """
    scale = min(1.0, VIDEO_SIDE / max(width, height))
    w, h = (max(2, 2 * round(v * scale / 2)) for v in (width, height))
    # second 0 is the start of the file, also when the picture starts after the sound
    filters = (
        f"scale={w}:{h},scdet=threshold={SCENE_THRESHOLD:g},"
        f"metadata=mode=print:key=lavfi.scd.time:file={CUTS_FILE},"
        f"fps={1 / SAMPLE_SEC:g}:round=up:start_time=0"
    )
    cmd = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-nostdin"]
    cmd += ["-i", str(path.resolve()), "-an", "-vf", filters]
    cmd += ["-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    # run inside `tmp`: a full Windows path would need escaping in the filter
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=tmp)
    with proc:
        try:
            n = 0
            while len(data := proc.stdout.read(w * h * 3)) == w * h * 3:
                yield n * SAMPLE_SEC, np.frombuffer(data, np.uint8).reshape(h, w, 3)
                n += 1
        finally:
            proc.kill()


def read_cuts(tmp: Path) -> list[float]:
    file = tmp / CUTS_FILE
    text = file.read_text() if file.is_file() else ""
    return sorted({float(v) for v in re.findall(r"lavfi\.scd\.time=([\d.]+)", text)})


def ffmpeg_bin() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")
    return ffmpeg


# -- choosing the artist ---------------------------------------------------------


def find_artist(uploads: list[Upload]) -> np.ndarray | None:
    """Average print of the person in the most uploads, or None if nobody repeats."""
    people: list[dict] = []
    for i, upload in enumerate(uploads):
        shots = [shot for shot in upload.shots if len(shot.faces) <= CROWD]
        for face in (f for shot in shots for f in shot.faces):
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


def in_front(shot: Shot, upload: Upload) -> list[Face]:
    """The faces a crop may follow: not the ones behind, nor the crowd."""
    crop = crop_size(upload.width, upload.height)[0]
    largest = max((f.w for f in shot.faces), default=0.0)
    if len(shot.faces) > CROWD and largest < 2 * np.median([f.w for f in shot.faces]):
        return []
    least = max(BACKGROUND * largest, MIN_FRAME * crop / upload.width)
    return [f for f in shot.faces if f.w >= least]


def artist_track(upload: Upload, artist: np.ndarray | None) -> list[tuple[float, Face]]:
    """(seconds, face) of the artist in each shot that shows them.

    If the artist is nowhere in this upload, the largest faces are followed.
    """
    shots = [Shot(s.sec, in_front(s, upload)) for s in upload.shots]
    if artist is not None:
        track = []
        for shot in shots:
            known = [f for f in shot.faces if f.print is not None]
            face = max(known, key=lambda f: float(f.print @ artist), default=None)
            if face is not None and float(face.print @ artist) >= SAME_PERSON:
                track.append((shot.sec, face))
        if len(track) >= max(1, MIN_SEEN * len(upload.shots)):
            return track
    biggest = [(s.sec, max(s.faces, key=lambda f: f.area)) for s in shots if s.faces]
    if len(biggest) < max(1, MIN_SEEN * len(upload.shots)):
        return []
    return biggest


def subject(upload: Upload, artist: np.ndarray | None) -> str:
    """Who an upload shows, for render: "artist" or "other".

    "other" lets render show a video anywhere in the song, so one look at the artist,
    or a face that cannot be told apart, is enough to be "artist".
    """
    found = [face for shot in upload.shots for face in shot.faces]
    if not found:
        return "other"
    prints = [face.print for face in found if face.print is not None]
    if artist is None or not prints:
        return "artist"
    return "artist" if any(float(p @ artist) >= SAME_PERSON for p in prints) else "other"


def audience(upload: Upload, artist: np.ndarray | None) -> bool:
    """Whether an upload shows the audience: several people, none of them the artist.

    It is shown whole: a crop would zoom in on one fan. While nobody knows who the
    artist is, a photo must be a crowd with nobody in front, and a video must show
    crowds for much of the time and hardly ever one person alone, as it does a band.
    """
    shots = [shot for shot in upload.shots if shot.faces]
    if not shots:
        return False
    counts = np.array([len(shot.faces) for shot in shots])
    if artist is not None and subject(upload, artist) == "other":
        return bool(np.median(counts) >= AUDIENCE)
    if len(shots) == 1:
        return bool(counts[0] > CROWD and not in_front(shots[0], upload))
    return bool(np.mean(counts > CROWD) >= CROWD_TIME and np.mean(counts == 1) <= ALONE_TIME)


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
    return write_photo(resize(image, WIDTH, HEIGHT), out)


def whole_photo(path: Path, out: Path) -> Path:
    """The whole photo in 9:16, over a blurred, darker copy, like render shows wide videos."""
    image = read_image(path)
    height, width = image.shape[:2]
    w, h = crop_size(width, height)
    left, top = (width - w) // 2, (height - h) // 2
    small = resize(image[top : top + h, left : left + w], WIDTH // 8, HEIGHT // 8)
    back = resize(cv2.GaussianBlur(small, (0, 0), 5), WIDTH, HEIGHT)
    back = cv2.convertScaleAbs(back, alpha=0.75)
    scale = min(WIDTH / width, HEIGHT / height)
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    left, top = (WIDTH - w) // 2, (HEIGHT - h) // 2
    back[top : top + h, left : left + w] = resize(image, w, h)
    return write_photo(back, out)


def resize(image: np.ndarray, width: int, height: int) -> np.ndarray:
    how = cv2.INTER_AREA if image.shape[0] > height else cv2.INTER_CUBIC
    return cv2.resize(image, (width, height), interpolation=how)


def write_photo(image: np.ndarray, out: Path) -> Path:
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise RuntimeError(f"cannot write {out.name}")
    out = out.with_suffix(".jpg")
    data.tofile(out)
    return out


if __name__ == "__main__":
    print(fetch_sface())
