"""The uploaded videos as takes: the whole video and the API's crop of each band member.

The API passes render the whole uploads and, in the media tags file
(contracts/media_tags.schema.json), one 9:16 crop per band member of each video.
Every crop starts at second 0 of the whole video and is as long, so one offset
shows the same moment in all of them. Render does no face detection: it only
picks, per segment, which of these views to show (see shots.py).

A video without views is a take of its whole file. Long takes are split into
their scenes (camera cuts found by ffmpeg's scdet on a small copy), so clips
draw footage from different parts and a cut inside one continuous scene can be
told apart from a cut to a new scene.

The same pass finds still cards: stretches of at least `STILL_MIN` seconds in
which the picture does not change at all (the end screen of a YouTube video,
a title card). Render never shows them. Real footage always moves a little:
even a locked-off camera on a calm band stays under `STILL_MAFD` for at most
about a second, while a card stays near 0 throughout. An upload that is still
from start to end is kept whole, so the clip is never left without footage.
"""

from __future__ import annotations

import json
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

from offbeat_render.timeline import is_image

log = logging.getLogger(__name__)

WIDE = 1.2  # width / height from which a take has more than one 9:16 picture in it
LONG_TAKE = 10.0  # seconds; longer takes are split into their scenes
SCENE_THRESHOLD = 15.0  # scdet score (0-100) that counts as a cut; light flashes score 14-44
STILL_MAFD = 0.1  # scdet mean frame difference (0-100) under which a frame is unchanged
STILL_MIN = 2.0  # seconds a picture must stay unchanged to count as a still card
STILL_GAP = 0.2  # seconds of encoder blips allowed inside one still card
SEEN_SLACK = 0.25  # seconds a member may be missing at the edges of a segment


@dataclass(frozen=True)
class View:
    """The API's 9:16 crop following one band member through a take."""

    name: str
    path: Path
    seen: tuple[tuple[float, float], ...] | None = None  # None: the whole take

    def visible(self, a: float, b: float) -> bool:
        """The member is in the crop from `a` to `b` seconds into the take."""
        if self.seen is None:
            return True
        return any(s0 - SEEN_SLACK <= a and b <= s1 + SEEN_SLACK for s0, s1 in self.seen)


@dataclass
class Take:
    """One uploaded video, its member views and what render knows about it."""

    path: Path
    length: float | None = None
    aspect: float = 9 / 16
    views: list[View] = field(default_factory=list)  # the lead first
    other: bool = False  # shows someone other than the artist
    cuts: list[float] = field(default_factory=list)  # scene cuts, seconds into the take
    stills: list[tuple[float, float]] = field(default_factory=list)  # still cards, never shown
    sync: float | None = None  # song time at which second 0 plays, see sync.py

    @property
    def wide(self) -> bool:
        return self.aspect >= WIDE

    def visible(self, a: float, b: float) -> list[View]:
        """Views whose member is in frame from `a` to `b`, the lead first."""
        return [v for v in self.views if v.visible(a, b)]

    def band(self) -> list[tuple[float, float]] | None:
        """When some band member is in the picture, as sorted, merged (start, end).

        None when render cannot tell: a take without views. Everything outside
        these ranges shows nobody from the band (the audience, the stage, a crowd).
        """
        if not self.views:
            return None
        end = self.length or float("inf")
        if any(v.seen is None for v in self.views):
            return [(0.0, end)]
        merged: list[list[float]] = []
        for a, b in sorted(r for v in self.views for r in v.seen or ()):
            a, b = max(0.0, a - SEEN_SLACK), min(end, b + SEEN_SLACK)
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            elif b > a:
                merged.append([a, b])
        return [(a, b) for a, b in merged]

    def crowd(self, a: float, b: float) -> bool:
        """Nobody from the band is in the picture for most of `a` to `b`."""
        band = self.band()
        if band is None or b <= a:
            return False
        shown = sum(max(0.0, min(b, d) - max(a, c)) for c, d in band)
        return shown < (b - a) / 2

    def scene(self, t: float) -> tuple[float, float]:
        """(start, end) of the scene playing at `t`; the last one ends at infinity."""
        i = bisect_right(self.cuts, t)
        start = self.cuts[i - 1] if i > 0 else 0.0
        end = self.cuts[i] if i < len(self.cuts) else float("inf")
        return start, end

    def steady(self, a: float, b: float) -> bool:
        """No camera cut between `a` and `b`."""
        return self.scene(a) == self.scene(max(a, b - 1e-3))

    def scenes(self) -> list[tuple[float, float]]:
        """Every scene of the take."""
        length = self.length or 0.0
        bounds = [0.0, *(c for c in self.cuts if 0.0 < c < length), length]
        return [(a, b) for a, b in pairwise(bounds) if b > a]

    def live(self, ranges: list[tuple[float, float]]) -> list[tuple[float, float]]:
        """`ranges` without the still cards."""
        for c, d in self.stills:
            ranges = [
                part
                for a, b in ranges
                for part in ((a, min(b, c)), (max(a, d), b))
                if part[1] > part[0]
            ]
        return ranges

    def shows_still(self, a: float, b: float) -> bool:
        """Some of `a` to `b` seconds into the take is a still card."""
        return any(a < d and c < b for c, d in self.stills)


def probe(path: Path) -> tuple[float | None, float | None]:
    """(length in seconds, width / height) of a video, None where ffprobe cannot tell."""
    exe = shutil.which("ffprobe")
    if exe is None:
        return None, None
    cmd = [exe, "-v", "error", "-select_streams", "v:0", "-of", "json"]
    cmd += ["-show_entries", "format=duration:stream=width,height", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    try:
        info = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return None, None
    try:
        length = float(info["format"]["duration"])
    except (KeyError, ValueError):
        length = None
    streams = info.get("streams") or [{}]
    w, h = streams[0].get("width"), streams[0].get("height")
    aspect = w / h if w and h else None
    return (length if length and length > 0 else None), aspect


def scan(path: Path) -> tuple[list[float], list[tuple[float, float]]]:
    """(camera cuts, still cards) of a video, seconds. Flickering lights and flashes
    count as cuts too."""
    with tempfile.TemporaryDirectory(prefix="offbeat_scenes_") as tmp:
        out = Path(tmp) / "frames.txt"
        target = str(out).replace("\\", "/")  # quoted in the graph, so ':' is fine
        graph = (
            f"scale=160:-2,scdet=threshold={SCENE_THRESHOLD},metadata=mode=print:file='{target}'"
        )
        cmd = [shutil.which("ffmpeg") or "ffmpeg", "-v", "error", "-nostdin"]
        cmd += ["-skip_loop_filter", "all", "-flags2", "fast", "-i", str(path)]
        cmd += ["-vf", graph, "-an", "-f", "null", "-"]
        subprocess.run(cmd, capture_output=True)
        text = out.read_text() if out.exists() else ""
    cuts = sorted({round(float(v), 3) for v in re.findall(r"lavfi\.scd\.time=([\d.]+)", text)})
    frames = [
        (float(t), float(d))
        for t, d in re.findall(r"pts_time:([\d.]+)\s+lavfi\.scd\.mafd=([\d.]+)", text)
    ]
    return cuts, still_cards(frames)


def scene_cuts(path: Path) -> list[float]:
    """Camera cuts in a video, seconds; flickering lights and flashes count too."""
    return scan(path)[0]


def still_cards(frames: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Still cards from (time, mean frame difference) per frame, as (start, end).

    Empty when the whole video is still: then it is all there is to show.
    """
    if len(frames) < 2:
        return []
    step = (frames[-1][0] - frames[0][0]) / (len(frames) - 1)
    end_of_video = frames[-1][0] + step
    runs: list[list[float]] = []
    start = None
    for i, (t, mafd) in enumerate(frames):
        if i > 0 and mafd < STILL_MAFD:
            # the frame equals the one before, so the still picture began there
            if start is None:
                start = frames[i - 1][0]
            continue
        if start is not None:
            runs.append([start, t])
            start = None
    if start is not None:
        runs.append([start, end_of_video])
    merged: list[list[float]] = []
    for run in runs:
        if merged and run[0] - merged[-1][1] <= STILL_GAP:
            merged[-1][1] = run[1]
        else:
            merged.append(run)
    cards = [(round(a, 3), round(b, 3)) for a, b in merged if b - a >= STILL_MIN]
    if sum(b - a for a, b in cards) >= (end_of_video - frames[0][0]) - STILL_MIN:
        return []
    return cards


def _views(entry: dict, base: Path | None) -> list[View]:
    """The views of one tags entry that exist on disk, the lead first."""
    raw = entry.get("views")
    if not isinstance(raw, dict):
        return []
    views = []
    for name, spec in raw.items():
        if not isinstance(spec, dict) or not spec.get("file"):
            continue
        path = Path(spec["file"])
        if not path.is_absolute() and base is not None:
            path = base / path
        if not path.is_file():
            log.warning("view %s not found: %s", name, path)
            continue
        seen = spec.get("seen")
        ranges = tuple((float(a), float(b)) for a, b in seen) if isinstance(seen, list) else None
        views.append(View(str(name), path, ranges))
    lead = entry.get("lead")
    return sorted(views, key=lambda v: v.name != lead) if lead else views


def load(
    videos: list[Path],
    tags: dict | None = None,
    base: Path | None = None,
    scenes: bool = True,
) -> list[Take]:
    """A take per video, in the same order. `base` is the folder of the tags file.

    Tags entries are matched by file name; untagged videos count as the artist
    and have no views. OFFBEAT_SCENES=0 or `scenes=False` skips the scene cuts.
    """
    entries = (tags or {}).get("media") or {}
    scenes = scenes and os.environ.get("OFFBEAT_SCENES", "1") != "0"
    takes = []
    for path in videos:
        path = Path(path)
        entry = entries.get(path.name)
        entry = entry if isinstance(entry, dict) else {}
        length, aspect = probe(path)
        take = Take(
            path,
            length=length,
            aspect=aspect or 9 / 16,
            views=_views(entry, base),
            other=entry.get("subject") == "other",
        )
        if scenes and length and length > LONG_TAKE:
            take.cuts, take.stills = scan(path)
            if take.stills:
                log.info("%s: still cards at %s are left out", path.name, take.stills)
        takes.append(take)
    return takes


def others(media: list[Path], tags: dict | None) -> set[Path]:
    """Uploads tagged as showing someone other than the artist (photos included)."""
    entries = (tags or {}).get("media") or {}
    return {
        m
        for m in media
        if isinstance(entries.get(Path(m).name), dict)
        and entries[Path(m).name].get("subject") == "other"
    }


def split_media(media: list[Path]) -> tuple[list[Path], list[Path]]:
    """(photos, videos), order kept."""
    media = [Path(m) for m in media]
    return [m for m in media if is_image(m)], [m for m in media if not is_image(m)]
