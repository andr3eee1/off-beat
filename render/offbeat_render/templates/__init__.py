"""Clip templates behind one interface.

Each template module has `NAME` and `plan(analysis, **options) -> Clip`. A
`Clip` holds the cuts, the overlay drawn on top (text, flash), the zoom punches
and the template's own summary fields. `with_poster` makes any clip end on the
poster. `render` turns any `Clip` and its shots
into an MP4, so callers never need to know which template they hold.
"""

from __future__ import annotations

import inspect
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from offbeat_render.ffmpeg import Shot, render_clip
from offbeat_render.timeline import MIN_SHOT, ClipPlan, downbeats
from offbeat_render.timeline import with_poster as poster_plan

# (workdir for text files, font file or None) -> ffmpeg filter chain or None
Overlay = Callable[[Path, Path | None], str | None]


@dataclass
class Clip:
    """A planned clip: what `render` needs, nothing about which footage it shows."""

    template: str
    plan: ClipPlan
    overlay: Overlay | None = None
    punches: dict[int, float] | None = None  # None: the default punch on every cut
    info: dict = field(default_factory=dict)  # extra summary fields
    poster: bool = False  # the last segment is the poster: no overlay or punch over it
    min_shot: float = MIN_SHOT  # seconds: the shortest shot this template cuts to


def with_poster(clip: Clip, analysis: dict) -> Clip:
    """`clip` ending on a poster that starts on a downbeat (see `timeline.with_poster`).

    A clip that would be nothing but the poster keeps no poster."""
    plan = poster_plan(clip.plan, downbeats(analysis), clip.min_shot)
    if len(plan.cuts) < 3:
        return clip
    info = {**clip.info, "poster_start": plan.cuts[-2]}
    return replace(clip, plan=plan, poster=True, info=info)


def render(
    clip: Clip,
    audio: Path,
    shots: list[Path | Shot],
    out: Path,
    threads: int | None = None,
    fontfile: Path | None = None,
) -> dict:
    """Render `clip` with one shot per segment and return its summary."""
    with tempfile.TemporaryDirectory(prefix="offbeat_text_") as tmp:
        chain = clip.overlay(Path(tmp), fontfile) if clip.overlay else None
        result = render_clip(
            clip.plan,
            audio,
            shots,
            out,
            overlay=chain,
            threads=threads,
            punches=clip.punches,
            poster=clip.poster,
        )
    return {**result, "template": clip.template, **clip.info}


def registry() -> dict:
    from offbeat_render.templates import (
        base,
        behind_the_scenes,
        drop_transition,
        karaoke,
        photo_dump,
        pov_lyrics,
    )

    mods = [base, pov_lyrics, photo_dump, drop_transition, karaoke, behind_the_scenes]
    return {m.NAME: m for m in mods}


def make(template: str, analysis: dict, **options) -> Clip:
    """Plan a `template` clip; options the template does not take are ignored."""
    module = registry().get(template)
    if module is None:
        raise ValueError(f"unknown template: {template}")
    params = inspect.signature(module.plan).parameters
    return module.plan(analysis, **{k: v for k, v in options.items() if k in params})
