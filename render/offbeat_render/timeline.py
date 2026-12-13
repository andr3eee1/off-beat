"""Where a clip's cuts fall in the track.

Every cut is a downbeat or a beat of the analysis. Cut times are turned into
frame indices relative to the clip start, so rounding never adds up: cut k is
always at frame round((t_k - start) * fps).
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

WIDTH = 1080
HEIGHT = 1920
FPS = 30
MIN_LEN = 7.0
MAX_LEN = 20.0
END_SLACK = 1.0  # seconds a clip may end short of its target to land on a downbeat
MIN_GAP_FRAMES = 4  # cuts closer than this would flash a single picture
MIN_SHOT = 2.5  # seconds: no shot is shorter, so a cut never comes too soon after the last
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def is_image(path: Path | str) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTS


@dataclass
class ClipPlan:
    """Cut points (seconds in the track) and their frame indices in the clip."""

    cuts: list[float]
    fps: int = FPS
    frames: list[int] = field(init=False)

    def __post_init__(self) -> None:
        if len(self.cuts) < 2:
            raise ValueError("a clip needs at least two cut points")
        t0 = self.cuts[0]
        self.frames = [round((t - t0) * self.fps) for t in self.cuts]
        if any(b <= a for a, b in pairwise(self.frames)):
            raise ValueError("cut points must be increasing and at least one frame apart")

    @property
    def start(self) -> float:
        return self.cuts[0]

    @property
    def end(self) -> float:
        return self.cuts[-1]

    @property
    def total_frames(self) -> int:
        return self.frames[-1]

    @property
    def duration(self) -> float:
        return self.total_frames / self.fps

    @property
    def segment_frames(self) -> list[int]:
        return [b - a for a, b in pairwise(self.frames)]

    def frame(self, t: float) -> int:
        """Frame of track time `t`, counted from the clip start."""
        return round((t - self.start) * self.fps)


def downbeats(analysis: dict) -> list[float]:
    return sorted({float(t) for t in analysis["downbeats"]})


def plan_cuts(
    bars: list[float],
    start: float | None = None,
    target_len: float = 12.0,
    bars_per_cut: int = 1,
    min_len: float = MIN_LEN,
    max_len: float = MAX_LEN,
    fps: int = FPS,
    min_shot: float = MIN_SHOT,
) -> ClipPlan:
    """Cuts every `bars_per_cut` downbeats from the downbeat nearest `start`, and
    never less than `min_shot` seconds after the last cut (more bars when the
    tempo is fast).

    The clip ends on the downbeat closest to `target_len` among those from
    `target_len - END_SLACK` to `max_len` (the last downbeat within `max_len` if
    there is none), and fails if it cannot reach `min_len`. A cut that would
    leave less than `min_shot` before the end is dropped.
    """
    if bars_per_cut < 1:
        raise ValueError("bars_per_cut must be >= 1")
    bars = sorted(set(bars))
    if len(bars) < 2:
        raise ValueError("need at least two downbeats")
    i0 = 0 if start is None else min(range(len(bars)), key=lambda i: abs(bars[i] - start))
    cuts = [bars[i0]]
    last = i0
    for i in range(i0 + 1, len(bars)):
        t = bars[i]
        if t - cuts[0] > max_len:
            break
        if i - last < bars_per_cut or t - cuts[-1] < min_shot:
            continue
        cuts.append(t)
        last = i
    start_t = cuts[0]
    reach = [b for b in bars if start_t < b <= start_t + max_len]
    if reach:
        near = [b for b in reach if b - start_t >= target_len - END_SLACK]
        end = min(near, key=lambda b: abs(b - start_t - target_len)) if near else reach[-1]
        inner = [c for c in cuts[1:] if c < end - 1e-6]
        while inner and end - inner[-1] < min_shot:
            inner.pop()
        cuts = [start_t, *inner, end]
    length = cuts[-1] - cuts[0]
    if length < min_len:
        raise ValueError(
            f"only {length:.2f}s of downbeats from {cuts[0]:.2f}s, need at least {min_len}s"
        )
    return ClipPlan(cuts=cuts, fps=fps)


def plan_from(
    analysis: dict,
    start: float,
    target_len: float = 12.0,
    bars_per_cut: int = 1,
    fps: int = FPS,
) -> ClipPlan:
    """Cuts from the downbeat at or before `start`, so nothing that starts there is cut off.

    Falls back to the track start when the downbeats after `start` are too few.
    """
    bars = downbeats(analysis)
    i = max(0, bisect_right(bars, start + 1e-6) - 1)
    try:
        return plan_cuts(bars, bars[i], target_len, bars_per_cut, fps=fps)
    except ValueError:
        return plan_cuts(bars, None, target_len, bars_per_cut, fps=fps)


def with_cuts(
    frame: ClipPlan,
    forced: Iterable[float],
    extra: Iterable[float],
    min_gap: int = MIN_GAP_FRAMES,
    min_shot: float = MIN_SHOT,
) -> ClipPlan:
    """`frame`'s start and end, every `forced` time, then each `extra` time inside the clip,
    in order, that is at least `min_gap` frames and `min_shot` seconds from every cut kept
    so far."""
    min_gap = max(min_gap, round(min_shot * frame.fps))
    kept: dict[int, float] = {frame.frame(frame.start): frame.start, frame.total_frames: frame.end}
    for t in forced:
        if frame.start <= t <= frame.end:
            kept.setdefault(frame.frame(t), t)
    for t in extra:
        f = frame.frame(t)
        if frame.start < t < frame.end and all(abs(f - k) >= min_gap for k in kept):
            kept[f] = t
    return ClipPlan(cuts=[kept[f] for f in sorted(kept)], fps=frame.fps)


POSTER_LEN = (1.5, 2.5)  # seconds the poster ideally shows at the end of a clip
POSTER_IDEAL = 2.0


def with_poster(plan: ClipPlan, bars: Iterable[float], min_shot: float = MIN_SHOT) -> ClipPlan:
    """`plan` with its last segment starting on the downbeat where the poster goes.

    That is the downbeat inside the clip that leaves the poster closest to
    `POSTER_IDEAL` seconds, preferring one inside `POSTER_LEN`. The clip keeps its
    start and end, so the poster takes time from the clip and adds none. A cut
    that would leave a shot shorter than `min_shot` before the poster is dropped.
    Without a usable downbeat, the existing last segment becomes the poster.
    """
    lo, hi = POSTER_LEN
    min_gap = MIN_GAP_FRAMES / plan.fps
    inside = [
        t
        for t in sorted({float(b) for b in bars} | set(plan.cuts[1:-1]))
        if plan.start + min_gap < t and plan.end - t >= lo / 2
    ]
    if not inside:
        return plan
    ranked = sorted(
        inside, key=lambda t: (not lo <= plan.end - t <= hi, abs(plan.end - t - POSTER_IDEAL))
    )
    at = ranked[0]
    kept = [c for c in plan.cuts[1:-1] if c <= at - min_shot]
    return ClipPlan(cuts=[plan.start, *kept, at, plan.end], fps=plan.fps)
