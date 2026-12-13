"""Frame the uploads of a job for 9:16 while its audio is analysed.

Photos are cropped so the artist's face is in the picture (faces.py), and photos of
the audience are shown whole, over a blurred copy. Videos stay
whole, so render can play them in time with the song, and get one 9:16 view per band
member next to them (views.py). `Framing.tags` tells render about both, in the shape
of contracts/media_tags.schema.json.

Nothing here can fail a job: with no face, an unreadable file or a timeout the upload
is used as it is, and render shows its middle or the full frame.

Settings (env):
- OFFBEAT_FACES: "0" turns this off.
- OFFBEAT_FRAMING_WAIT: seconds the job waits for this once the audio is analysed (default
  30). More is only waited when there are videos: photos are quick.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from concurrent import futures
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import faces, views
from .joblog import carry

log = logging.getLogger(__name__)

WORKERS = 3  # uploads handled at once; the audio analysis needs the CPU too
FIRST_VIEWS = 2  # of a video, written before the others
WAIT_SEC = 30.0  # how long render waits for framing once the audio is analysed
STOP_SEC = 5.0  # and for what still runs to stop after that


@dataclass
class Found:
    """What is known so far, by place in the list of uploads."""

    subjects: dict[int, str] = field(default_factory=dict)
    views: dict[int, list[tuple[views.View, Path]]] = field(default_factory=dict)
    planned: dict[int, int] = field(default_factory=dict)  # how many views a video gets


def frame_media(
    media: list[Path],
    out_dir: Path,
    make_finder: Callable[[], faces.Finder] | None = None,
    result: list[Path] | None = None,
    stop: threading.Event | None = None,
    found: Found | None = None,
) -> list[Path]:
    """The same list, with photos replaced by their 9:16 version where needed.

    `result` and `found` are filled in as files get ready. Once `stop` is set nothing
    new starts, and videos being worked on are given up.
    """
    result = list(media) if result is None else result
    found = found or Found()
    stop = stop or threading.Event()
    plans_of: dict[int, list[views.View]] = {}
    local = threading.local()  # OpenCV's models are not safe to share between threads

    def look(path: Path) -> faces.Upload | None:
        if stop.is_set():
            return None
        try:
            if not hasattr(local, "finder"):
                local.finder = (make_finder or faces.Finder)()
            return faces.scan(path, local.finder, stop)
        except faces.Stopped:
            return None
        except Exception as e:
            log.warning("no face search in %s: %s", path.name, e)
            return None

    def crop(i: int) -> None:
        path, upload = media[i], uploads[i]
        if upload is None or stop.is_set():
            return
        try:
            if faces.is_image(path) and faces.audience(upload, artist):
                result[i] = faces.whole_photo(path, out_dir / path.name)
            elif faces.is_image(path):
                track = faces.artist_track(upload, artist)
                plan = faces.plan_crop(track, upload.width, upload.height) if track else None
                if plan is not None:
                    result[i] = faces.crop_photo(path, out_dir / path.name, plan[1][0], plan[2][0])
            elif plans := plans_of.get(i):
                # the lead and one more first: if time runs out, render has those
                for some in (plans[:FIRST_VIEWS], plans[FIRST_VIEWS:]):
                    if some and not stop.is_set():
                        files = views.write(
                            path, some, out_dir / "views", upload.width, upload.height, stop
                        )
                        ready = list(zip(some, files, strict=True))
                        found.views[i] = found.views.get(i, []) + ready
        except faces.Stopped:
            pass
        except Exception as e:
            log.warning("could not keep the face in frame in %s: %s", path.name, e)

    out_dir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="faces") as pool:
        uploads = list(pool.map(carry(look), media))
        artist = faces.find_artist([u for u in uploads if u])
        for i, upload in enumerate(uploads):
            if upload:
                fans = faces.audience(upload, artist)
                found.subjects[i] = "other" if fans else faces.subject(upload, artist)
        for i, upload in enumerate(uploads):
            if upload and not faces.is_image(media[i]):
                try:
                    plans_of[i] = views.plan(upload, artist)
                except Exception as e:
                    log.warning("no close-ups of the members in %s: %s", media[i].name, e)
                found.planned[i] = len(plans_of.get(i, []))
        # photos first: they are quick, so they are ready even if time runs out
        order = sorted(range(len(media)), key=lambda i: not faces.is_image(media[i]))
        list(pool.map(carry(crop), order))
    return result


def wait_setting(media: list[Path]) -> float:
    value = os.environ.get("OFFBEAT_FRAMING_WAIT") or WAIT_SEC
    try:
        wait = float(value)
        if not 0 <= wait < float("inf"):
            raise ValueError
    except ValueError:
        log.warning("OFFBEAT_FRAMING_WAIT must be a number of seconds, not %r", value)
        wait = WAIT_SEC
    return min(wait, WAIT_SEC) if all(faces.is_image(m) for m in media) else wait


class Framing:
    """Framing that runs in the background until `result` is asked for."""

    def __init__(self, media: list[Path], out_dir: Path) -> None:
        self.media = media
        self.ready = list(media)  # originals; photos are replaced as they are framed
        self.found = Found()
        self.stop = threading.Event()
        self.future: Future | None = None
        if os.environ.get("OFFBEAT_FACES", "1") == "0":
            return
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="framing")
        self.future = pool.submit(
            carry(frame_media),
            list(media),
            out_dir,
            result=self.ready,
            stop=self.stop,
            found=self.found,
        )
        pool.shutdown(wait=False)

    def result(
        self, tick: Callable[[], None] = lambda: None, wait: float | None = None
    ) -> list[Path]:
        wait = wait_setting(self.media) if wait is None else wait
        deadline = time.monotonic() + wait
        while self.future and not self.future.done():
            if time.monotonic() > deadline:
                self.stop.set()
                futures.wait([self.future], STOP_SEC)  # so its files are gone
                self.say_what_is_missing(wait)
                break
            tick()
            time.sleep(0.1)
        if self.future and self.future.done() and (error := self.future.exception()):
            log.warning("framing faces failed: %s", error)
        return list(self.ready)

    def say_what_is_missing(self, wait: float) -> None:
        planned, done = dict(self.found.planned), dict(self.found.views)
        videos = [i for i, m in enumerate(self.media) if not faces.is_image(m)]
        unseen = sum(i not in planned for i in videos)
        views_left = sum(n - len(done.get(i, [])) for i, n in planned.items())
        left = [f"{views_left} views unfinished"] if views_left else []
        left += [f"{unseen} videos not searched for faces yet"] if unseen else []
        if left:
            log.warning(
                "member close-ups skipped: framing stopped after %g s (%s). "
                "OFFBEAT_FRAMING_WAIT can give it longer",
                wait,
                ", ".join(left),
            )
        else:
            log.warning("framing stopped after %g s, the rest is used as uploaded", wait)

    def tags(self, media: list[Path], folder: Path) -> dict:
        """contracts/media_tags.schema.json for `media`, the list `result` gave.

        `folder` is where the tags file goes: the paths in it start from there.
        """
        tags = {}
        for i, who in sorted(dict(self.found.subjects).items()):
            entry: dict = {"subject": who}
            if found := self.found.views.get(i):
                entry["lead"] = found[0][0].name
                entry["views"] = {
                    view.name: {
                        "file": file.relative_to(folder).as_posix(),
                        "seen": [list(r) for r in view.seen],
                    }
                    for view, file in found
                }
            tags[media[i].name] = entry
        return {"media": tags}


def start(media: list[Path], out_dir: Path) -> Framing:
    return Framing(media, out_dir)
