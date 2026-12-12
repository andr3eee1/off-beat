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
    sync: float | None = None  # song time at which second 0 plays, see sync.py

    @property
    def wide(self) -> bool:
        return self.aspect >= WIDE

    def visible(self, a: float, b: float) -> list[View]:
        """Views whose member is in frame from `a` to `b`, the lead first."""
        return [v for v in self.views if v.visible(a, b)]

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


def scene_cuts(path: Path) -> list[float]:
    """Camera cuts in a video, seconds; flickering lights and flashes count too."""
    with tempfile.TemporaryDirectory(prefix="offbeat_scenes_") as tmp:
        out = Path(tmp) / "cuts.txt"
        target = str(out).replace("\\", "/")  # quoted in the graph, so ':' is fine
        graph = (
            f"scale=160:-2,scdet=threshold={SCENE_THRESHOLD},"
            f"metadata=mode=print:key=lavfi.scd.time:file='{target}'"
        )
        cmd = [shutil.which("ffmpeg") or "ffmpeg", "-v", "error", "-nostdin"]
        cmd += ["-skip_loop_filter", "all", "-flags2", "fast", "-i", str(path)]
        cmd += ["-vf", graph, "-an", "-f", "null", "-"]
        subprocess.run(cmd, capture_output=True)
        text = out.read_text() if out.exists() else ""
    return sorted({round(float(v), 3) for v in re.findall(r"lavfi\.scd\.time=([\d.]+)", text)})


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
            take.cuts = scene_cuts(path)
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
