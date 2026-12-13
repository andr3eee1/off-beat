"""Template photo_dump: a fast slideshow, a new picture every beat or two.

Cuts go on downbeats, then every `beats_per_photo`-th beat counted from the
clip start. By default that step follows the tempo: the fewest beats that last
at least `PHOTO_STEP` seconds, so a new picture comes every 0.5-1 s (every beat
at 120 bpm, every other beat at 170 bpm). No picture is shorter than
`PHOTO_MIN_SHOT`, instead of the video templates' `MIN_SHOT`.
"""

from __future__ import annotations

import math
from dataclasses import replace

from offbeat_render.templates import Clip
from offbeat_render.timeline import downbeats, plan_from, with_cuts

NAME = "photo_dump"
PHOTO_STEP = 0.45  # seconds: the shortest beat step a picture is shown for
PHOTO_MIN_SHOT = 0.4  # seconds: no picture is shorter


def beat_step(beats: list[float]) -> int:
    """Beats per picture for this tempo: the fewest that last `PHOTO_STEP` seconds."""
    gaps = sorted(b - a for a, b in zip(beats, beats[1:], strict=False) if b > a)
    if not gaps:
        return 1
    period = gaps[len(gaps) // 2]
    return max(1, math.ceil(PHOTO_STEP / period - 1e-6))


def plan(
    analysis: dict,
    target_len: float = 12.0,
    beats_per_photo: int | None = None,
    start: float | None = None,
) -> Clip:
    """By default from the hook (the part people know), else the track start."""
    if beats_per_photo is not None and beats_per_photo < 1:
        raise ValueError("beats_per_photo must be >= 1")
    hook = analysis.get("hook") or {}
    t = float(hook.get("start", 0.0)) if start is None else start
    frame = plan_from(analysis, t, target_len)
    beats = [
        b for b in sorted({float(b) for b in analysis.get("beats") or []}) if frame.frame(b) >= 0
    ]
    step = beats_per_photo or beat_step(beats)
    cuts = with_cuts(frame, [], [*downbeats(analysis), *beats[::step]], min_shot=PHOTO_MIN_SHOT)
    clip = Clip(NAME, cuts, info={"beats_per_photo": step})
    return replace(clip, min_shot=PHOTO_MIN_SHOT)
