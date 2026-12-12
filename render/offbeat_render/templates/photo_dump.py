"""Template photo_dump: a slideshow, a new picture on a downbeat.

Cuts go on downbeats, then on every `beats_per_photo`-th beat counted from the
clip start, each at least `MIN_SHOT` seconds from every other cut.
"""

from __future__ import annotations

from offbeat_render.templates import Clip
from offbeat_render.timeline import downbeats, plan_from, with_cuts

NAME = "photo_dump"


def plan(
    analysis: dict,
    target_len: float = 12.0,
    beats_per_photo: int = 2,
    start: float | None = None,
) -> Clip:
    """By default from the hook (the part people know), else the track start."""
    if beats_per_photo < 1:
        raise ValueError("beats_per_photo must be >= 1")
    hook = analysis.get("hook") or {}
    t = float(hook.get("start", 0.0)) if start is None else start
    frame = plan_from(analysis, t, target_len)
    beats = [
        b for b in sorted({float(b) for b in analysis.get("beats") or []}) if frame.frame(b) >= 0
    ]
    cuts = with_cuts(frame, [], [*downbeats(analysis), *beats[::beats_per_photo]])
    return Clip(NAME, cuts)
