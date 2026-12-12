"""Template drop_transition: a dark build-up, then a hard flash exactly on the drop.

Before the drop the picture is grayscale and darkened and changes on
downbeats. The drop is a cut: its frame is round((drop - start) * fps), the same
rounding as every cut, and it is the first frame of a white flash that fades
over `FLASH_FRAMES`, under a harder zoom punch. After the drop the picture is
in colour and changes on beats. No shot is shorter than `MIN_SHOT`.

The drop comes from `drop`, then `drops`, then `drop` sections. If none fits,
the clip starts at the track start and its middle downbeat stands in.
"""

from __future__ import annotations

from pathlib import Path

from offbeat_render.ffmpeg import default_punches
from offbeat_render.templates import Clip
from offbeat_render.timeline import MIN_LEN, MIN_SHOT, ClipPlan, downbeats, plan_cuts, with_cuts

NAME = "drop_transition"
MIN_BUILD = 4.0
MIN_AFTER = MIN_SHOT
FLASH_FRAMES = 6
BUILD_BRIGHTNESS = -1.5
DROP_PUNCH = 0.18


def candidates(analysis: dict) -> list[float]:
    """Drop times in order of preference: `drops`, then starts of `drop` sections."""
    seen: list[float] = []
    sections = [s["start"] for s in analysis.get("sections") or [] if s.get("label") == "drop"]
    for t in [*(analysis.get("drops") or []), *sections]:
        if all(abs(float(t) - s) > 1e-6 for s in seen):
            seen.append(float(t))
    return seen


def _around(bars: list[float], drop: float, target_len: float, build: float) -> ClipPlan | None:
    """Downbeat-bounded clip with about `build` seconds before `drop`, or None."""
    before = [t for t in bars if t <= drop - MIN_BUILD]
    if not before:
        return None
    fits = [t for t in before if t <= drop - build]
    start = fits[-1] if fits else before[0]
    try:
        frame = plan_cuts(bars, start, max(target_len, MIN_LEN, drop - start + MIN_AFTER))
    except ValueError:
        return None
    return frame if frame.end - drop >= MIN_AFTER else None


def plan(
    analysis: dict,
    target_len: float = 12.0,
    build: float | None = None,
    drop: float | None = None,
) -> Clip:
    bars = downbeats(analysis)
    build = max(target_len / 2 if build is None else build, MIN_BUILD)
    frame, at = None, None
    for d in ([float(drop)] if drop is not None else []) + candidates(analysis):
        frame = _around(bars, d, target_len, build)
        if frame is not None:
            at = d
            break
    if frame is None:
        frame = plan_cuts(bars, None, target_len)
        inner = frame.cuts[1:-1]
        mid = (frame.start + frame.end) / 2
        at = min(inner, key=lambda t: abs(t - mid)) if inner else mid
    beats = [b for b in sorted({float(b) for b in analysis.get("beats") or []}) if b > at]
    cuts = with_cuts(frame, [at], [*[t for t in bars if t < at], *beats])
    f = cuts.frame(at)

    def overlay(workdir: Path, fontfile: Path | None) -> str:
        filters = [f"hue=s=0:b={BUILD_BRIGHTNESS}:enable='lt(n,{f})'"]
        for k in range(FLASH_FRAMES):
            alpha = round(1.0 - k / FLASH_FRAMES, 2)
            filters.append(
                f"drawbox=x=0:y=0:w=iw:h=ih:color=white@{alpha}:t=fill:enable='eq(n,{f + k})'"
            )
        return ",".join(filters)

    punches = {**default_punches(cuts), f: DROP_PUNCH}
    return Clip(NAME, cuts, overlay, punches, info={"drop": at, "drop_frame": f})
