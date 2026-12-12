"""Template base: the uploads cut on downbeats, no overlay."""

from __future__ import annotations

from offbeat_render.templates import Clip
from offbeat_render.timeline import downbeats, plan_cuts

NAME = "base"


def plan(
    analysis: dict, target_len: float = 12.0, bars_per_cut: int = 2, start: float | None = None
) -> Clip:
    """Cuts every `bars_per_cut` downbeats from the downbeat nearest `start`."""
    cuts = plan_cuts(downbeats(analysis), start, target_len, bars_per_cut)
    return Clip(NAME, cuts)
