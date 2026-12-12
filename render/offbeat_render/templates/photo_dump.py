"""Template photo_dump: a fast slideshow, a new picture on every beat.

Every downbeat inside the clip is a cut, and so is every `beats_per_photo`-th
beat counted from the clip start. Beats within `MIN_GAP_FRAMES` of another cut
are left out, so a beat next to a downbeat never flashes a single frame.
"""

from __future__ import annotations

from offbeat_render.templates import Clip
from offbeat_render.timeline import downbeats, plan_from, with_cuts

NAME = "photo_dump"


def plan(
    analysis: dict,
    target_len: float = 12.0,
    beats_per_photo: int = 1,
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
    cuts = with_cuts(frame, downbeats(analysis), beats[::beats_per_photo])
    return Clip(NAME, cuts)
