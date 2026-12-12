"""Template drop_transition: a dark build-up, then a hard flash exactly on the drop.

The clip starts and ends on downbeats like every clip and puts the drop inside
it. Before the drop the picture is grayscale and darkened and changes on every
downbeat. The drop itself is a cut: its frame is round((drop - start) * fps),
the same rounding as every other cut, and it is the first frame of a white
flash that fades out over `FLASH_FRAMES`. After the drop the picture is in full
colour and changes on every beat. Downbeats or beats that would land within
`MIN_GAP_FRAMES` of the drop or another cut are dropped, so no flash frames.

The drop comes from `drops`, then from the start of a `drop` section. If no
drop fits (too few downbeats around it), the clip starts at the track start and
the downbeat nearest its middle stands in for the drop.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from offbeat_render.pipeline import (
    FPS,
    MIN_LEN,
    ClipPlan,
    default_punches,
    plan_cuts,
    render_clip,
)

NAME = "drop_transition"
MIN_GAP_FRAMES = 4
MIN_BUILD = 4.0
MIN_AFTER = 3.0
FLASH_FRAMES = 6
BUILD_BRIGHTNESS = -1.5
DROP_PUNCH = 0.18  # the drop cut zooms in harder than the others, under the flash


@dataclass(frozen=True)
class DropPlan:
    """The clip cuts plus where the drop sits in them."""

    clip: ClipPlan
    drop: float

    @property
    def drop_frame(self) -> int:
        return round((self.drop - self.clip.start) * self.clip.fps)


def drop_candidates(analysis: dict) -> list[float]:
    """Drop times in order of preference: `drops`, then starts of `drop` sections."""
    seen: list[float] = []
    sections = [s["start"] for s in analysis.get("sections") or [] if s.get("label") == "drop"]
    for t in [*(analysis.get("drops") or []), *sections]:
        t = float(t)
        if all(abs(t - s) > 1e-6 for s in seen):
            seen.append(t)
    return seen


def _frame_around(
    bars: list[float], drop: float, target_len: float, build: float, fps: int
) -> ClipPlan | None:
    """Downbeat-bounded clip with about `build` seconds before `drop`, or None if it won't fit."""
    before = [t for t in bars if t <= drop - MIN_BUILD]
    if not before:
        return None
    # last downbeat that still leaves `build` seconds, else the earliest one that leaves MIN_BUILD
    fits = [t for t in before if t <= drop - build]
    start = fits[-1] if fits else before[0]
    try:
        # long enough to show at least MIN_AFTER seconds after the drop (plan_cuts caps at MAX_LEN)
        length = max(target_len, MIN_LEN, drop - start + MIN_AFTER)
        frame = plan_cuts(bars, start=start, target_len=length, fps=fps)
    except ValueError:
        return None
    if frame.end - drop < MIN_AFTER:
        return None
    return frame


def plan(
    analysis: dict,
    target_len: float = 12.0,
    build: float | None = None,
    fps: int = FPS,
    drop: float | None = None,
) -> DropPlan:
    """Cuts on every downbeat before the drop, on the drop, and on every beat after it.

    `drop`, if given, is tried before the drops found in the analysis.
    """
    bars = sorted(set(analysis["downbeats"]))
    if build is None:
        build = target_len / 2
    build = max(build, MIN_BUILD)

    candidates = drop_candidates(analysis)
    if drop is not None:
        candidates = [float(drop), *candidates]
    frame, drop = None, None
    for d in candidates:
        frame = _frame_around(bars, d, target_len, build, fps)
        if frame is not None:
            drop = d
            break
    if frame is None:
        frame = plan_cuts(bars, target_len=target_len, fps=fps)
        inner = frame.cuts[1:-1]
        mid = (frame.start + frame.end) / 2
        drop = min(inner, key=lambda t: abs(t - mid)) if inner else mid

    start, end = frame.start, frame.end

    def to_frame(t: float) -> int:
        return round((t - start) * fps)

    kept = [drop]
    kept_frames = [to_frame(drop)]

    def add(t: float, force: bool = False) -> None:
        f = to_frame(t)
        if force or all(abs(f - k) >= MIN_GAP_FRAMES for k in kept_frames):
            kept.append(t)
            kept_frames.append(f)

    add(start, force=True)
    add(end, force=True)
    for t in bars:
        if start < t < end:
            add(t)
    for t in sorted(set(analysis.get("beats") or [])):
        if drop < t < end:
            add(t)
    return DropPlan(clip=ClipPlan(cuts=sorted(set(kept)), fps=fps), drop=drop)


def overlay(dp: DropPlan) -> str:
    """Grayscale, darker build-up, then a white flash fading out from the drop frame."""
    f = dp.drop_frame
    filters = [f"hue=s=0:b={BUILD_BRIGHTNESS}:enable='lt(n,{f})'"]
    for k in range(FLASH_FRAMES):
        alpha = round(1.0 - k / FLASH_FRAMES, 2)
        filters.append(
            f"drawbox=x=0:y=0:w=iw:h=ih:color=white@{alpha}:t=fill:enable='eq(n,{f + k})'"
        )
    return ",".join(filters)


def punches(dp: DropPlan) -> dict[int, float]:
    """The usual punch on every cut, and a harder one on the drop."""
    return {**default_punches(dp.clip), dp.drop_frame: DROP_PUNCH}


def render(
    analysis: dict,
    audio: Path,
    media: list[Path],
    out: Path,
    target_len: float = 12.0,
    build: float | None = None,
    threads: int | None = None,
    drop: float | None = None,
) -> dict:
    """Render one drop_transition clip and return the render summary."""
    dp = plan(analysis, target_len=target_len, build=build, drop=drop)
    result = render_clip(
        dp.clip, audio, media, out, overlay=overlay(dp), threads=threads, punches=punches(dp)
    )
    result["template"] = NAME
    result["drop"] = dp.drop
    result["drop_frame"] = dp.drop_frame
    return result
