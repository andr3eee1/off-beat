"""Leave out the photos that would spoil a clip.

Artists upload whatever is on the phone. Render shows every photo it gets, so a
shaken or near-black one lands on a downbeat like any other. Before framing and
render, this drops photos that are:

1. blurred: even their steepest edges are ramps, in at least one direction (a
   shaken photo stays sharp along the movement);
2. too dark or washed out to see anything;
3. almost the same as a better one, like the frames of a burst.

Only clear cases are dropped, and MIN_KEEP photos always stay, the best of the bad
if it comes to that. Videos are never touched. Nothing here can fail a job: a photo
that cannot be judged is kept.

Settings (env):
- OFFBEAT_PHOTOS: "0" turns this off.
"""

from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .faces import is_image, read_image
from .joblog import carry

log = logging.getLogger(__name__)

MIN_KEEP = 5
WORKERS = 4

SIDE = 1024  # photos are judged at this size, close to how clips show them
TILES = 8  # per side: a sharp face on a soft background is a sharp photo
BEST_TILE = 3  # judged by its 3rd sharpest tile, so a speck of dust is not enough
EDGE_SPAN = 8  # pixels on each side of an edge, to measure its full height
MIN_EDGE = 14  # lower ones are texture or noise and say nothing about focus
EDGE_SHARE = 0.1  # of a tile, to judge it by them
MIN_SHARPNESS = 0.5  # clear photos score 0.7 and more, badly blurred ones 0.2 to 0.4
DARK = 50  # of 255: not even the highlights are brighter
BRIGHT = 225  # not even the shadows are darker

THUMB = 24
SAME_PATTERN = 0.93  # correlation of the thumbnails
SAME_COLOR = 25  # difference of the average colours, of 255


@dataclass
class Look:
    """What a photo looks like. `sharpness` is None when it has no edges to judge."""

    sharpness: float | None
    dark: bool
    bright: bool
    portrait: bool
    color: np.ndarray
    pattern: np.ndarray

    @property
    def problem(self) -> str | None:
        if self.dark:
            return "too dark"
        if self.bright:
            return "washed out"
        if self.sharpness is not None and self.sharpness < MIN_SHARPNESS:
            return "blurred"
        return None

    @property
    def rank(self) -> tuple[bool, float]:
        """Higher is better."""
        return self.problem is None, self.sharpness or 0.0


def sharpness(gray: np.ndarray) -> float | None:
    """How steep the edges are: the steepest one-pixel change near an edge, as a share
    of its height (over 1 where there is fine detail too)."""
    gray = gray.astype(np.float32)
    height, width = gray.shape
    pad = EDGE_SPAN
    if min(height, width) < TILES * 4 + 2 * pad:
        return None

    def moved(dy: int, dx: int) -> np.ndarray:
        return gray[pad + dy : height - pad + dy, pad + dx : width - pad + dx]

    def tiles(values: np.ndarray) -> np.ndarray:
        h, w = (n // TILES for n in values.shape)
        values = values[: h * TILES, : w * TILES].reshape(TILES, h, TILES, w)
        return values.transpose(0, 2, 1, 3).reshape(TILES * TILES, -1)[:, ::7]

    near = np.ones((2 * pad + 1, 2 * pad + 1), np.uint8)
    worst = np.full(TILES * TILES, np.inf)
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        step = cv2.dilate(np.abs(moved(dy, dx) - moved(0, 0)), near)  # steepest place nearby
        edge = np.abs(moved(pad * dy, pad * dx) - moved(-pad * dy, -pad * dx))
        is_edge = tiles(edge) >= MIN_EDGE
        steep = np.where(is_edge, tiles(step) / np.maximum(tiles(edge), 1), 0)
        steep = np.percentile(steep, 95, axis=1)
        # a direction with no edges says nothing
        worst = np.minimum(worst, np.where(is_edge.mean(axis=1) >= EDGE_SHARE, steep, np.inf))
    seen = np.sort(worst[np.isfinite(worst)])
    return float(seen[-min(BEST_TILE, len(seen))]) if len(seen) else None


def look(image: np.ndarray) -> Look:
    height, width = image.shape[:2]
    scale = min(1.0, SIDE / max(height, width))
    if scale < 1:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    thumb = cv2.resize(image, (THUMB, THUMB), interpolation=cv2.INTER_AREA).astype(np.float32)
    thumb = cv2.GaussianBlur(thumb, (0, 0), 1)  # a burst moves a little between frames
    color = thumb.mean(axis=(0, 1))
    pattern = (thumb - color).flatten()
    return Look(
        sharpness=sharpness(gray),
        dark=bool(np.percentile(gray, 98) < DARK),
        bright=bool(np.percentile(gray, 5) > BRIGHT),
        portrait=height > width,
        color=color,
        pattern=pattern / max(float(np.linalg.norm(pattern)), 1e-6),
    )


def same(a: Look, b: Look) -> bool:
    return (
        a.portrait == b.portrait
        and float(a.pattern @ b.pattern) >= SAME_PATTERN
        and float(np.abs(a.color - b.color).max()) <= SAME_COLOR
    )


def choose(looks: dict[int, Look], keep: int = MIN_KEEP) -> dict[int, str]:
    """Photos to leave out and why, never leaving fewer than `keep`."""
    out: dict[int, str] = {}
    good: list[int] = []
    for i in sorted(looks, key=lambda i: looks[i].rank, reverse=True):
        if problem := looks[i].problem:
            out[i] = problem
        elif any(same(looks[i], looks[j]) for j in good):
            out[i] = "repeated"
        else:
            good.append(i)
    # too few left: a repeated photo is better than a bad one
    for i in sorted(out, key=lambda i: looks[i].rank, reverse=True)[: max(0, keep - len(good))]:
        del out[i]
    return out


def pick(media: list[Path]) -> list[Path]:
    """The uploads worth showing, in the same order."""
    if os.environ.get("OFFBEAT_PHOTOS", "1") == "0":
        return list(media)
    photos = [i for i, path in enumerate(media) if is_image(path)]
    if len(photos) <= MIN_KEEP:
        return list(media)

    def judge(i: int) -> Look | None:
        try:
            image = read_image(media[i])
            return None if image is None else look(image)
        except Exception as e:
            log.warning("could not judge %s: %s", media[i].name, e)
            return None

    with ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="photos") as pool:
        looks = dict(zip(photos, pool.map(carry(judge), photos), strict=True))
    unknown = sum(v is None for v in looks.values())
    out = choose({i: v for i, v in looks.items() if v}, MIN_KEEP - unknown)
    if out:
        reasons = ", ".join(f"{media[i].name} ({why})" for i, why in sorted(out.items()))
        log.warning("left out %d of %d photos: %s", len(out), len(photos), reasons)
    return [path for i, path in enumerate(media) if i not in out]
