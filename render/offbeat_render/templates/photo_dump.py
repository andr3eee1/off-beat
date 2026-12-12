"""Template photo_dump: a fast slideshow where the photo changes on every beat.

The clip starts and ends on downbeats like every clip. Inside it, every
downbeat is a cut, and so is every `beats_per_photo`-th beat counted from the
clip start. Beats that would land within `MIN_GAP_FRAMES` of another cut are
dropped, so a beat sitting on (or next to) a downbeat never makes a flash frame.
Media are cycled over the segments, so a few photos are enough.
"""

from __future__ import annotations

from bisect import bisect_right
from pathlib import Path

from offbeat_render.pipeline import FPS, ClipPlan, plan_cuts, render_clip

NAME = "photo_dump"
MIN_GAP_FRAMES = 4


def clip_start(analysis: dict) -> float:
    """Start at the hook (high energy, the part people know), else the track start."""
    hook = analysis.get("hook") or {}
    return float(hook.get("start", 0.0))


def plan(
    analysis: dict,
    target_len: float = 12.0,
    beats_per_photo: int = 1,
    fps: int = FPS,
    start: float | None = None,
) -> ClipPlan:
    """Downbeat-bounded clip with a cut on every downbeat and every `beats_per_photo` beats.

    It starts on the downbeat at or before `start` (default `clip_start`).
    """
    if beats_per_photo < 1:
        raise ValueError("beats_per_photo must be >= 1")
    bars = sorted(set(analysis["downbeats"]))
    t = clip_start(analysis) if start is None else start
    i = max(0, bisect_right(bars, t + 1e-6) - 1)
    try:
        frame = plan_cuts(bars, start=bars[i], target_len=target_len, fps=fps)
    except ValueError:
        # not enough downbeats after the hook: fall back to the start of the track
        frame = plan_cuts(bars, target_len=target_len, fps=fps)
    start, end = frame.start, frame.end

    def to_frame(t: float) -> int:
        return round((t - start) * fps)

    kept = [t for t in bars if start <= t <= end]
    kept_frames = [to_frame(t) for t in kept]
    # counted from the clip start, so beats_per_photo=2 cuts on beats 0, 2, 4, ... of the clip
    beats = [t for t in sorted(set(analysis.get("beats") or [])) if to_frame(t) >= 0 and t < end]
    for t in beats[::beats_per_photo]:
        f = to_frame(t)
        if all(abs(f - k) >= MIN_GAP_FRAMES for k in kept_frames):
            kept.append(t)
            kept_frames.append(f)
    return ClipPlan(cuts=sorted(kept), fps=fps)


def render(
    analysis: dict,
    audio: Path,
    media: list[Path],
    out: Path,
    target_len: float = 12.0,
    beats_per_photo: int = 1,
    threads: int | None = None,
    start: float | None = None,
) -> dict:
    """Render one photo_dump clip and return the render summary."""
    clip = plan(analysis, target_len=target_len, beats_per_photo=beats_per_photo, start=start)
    result = render_clip(clip, audio, media, out, threads=threads)
    result["template"] = NAME
    return result
