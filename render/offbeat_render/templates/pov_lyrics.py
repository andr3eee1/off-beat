"""Template pov_lyrics: a "POV: ..." caption on top, the current lyric line below.

The clip starts on the downbeat at or before `start` (by default the first
lyric of the hook), so no line is cut off, and each lyric line shows exactly on
the frames it is sung (see `text.lyric_cues`).
"""

from __future__ import annotations

from pathlib import Path

from offbeat_render.templates import Clip
from offbeat_render.text import drawtext_block, lyric_cues
from offbeat_render.timeline import plan_from

NAME = "pov_lyrics"
DEFAULT_POV = "POV: this song is stuck in your head"
POV_FONTSIZE = 64
LYRIC_FONTSIZE = 84


def hook_start(analysis: dict) -> float:
    """First lyric inside the hook, else the hook start, else the first lyric, else 0."""
    hook = analysis.get("hook") or {}
    lyrics = sorted(float(ly["start"]) for ly in analysis.get("lyrics") or [])
    if hook:
        inside = [t for t in lyrics if hook["start"] <= t < hook["end"]]
        return inside[0] if inside else float(hook["start"])
    return lyrics[0] if lyrics else 0.0


def plan(
    analysis: dict,
    target_len: float = 12.0,
    bars_per_cut: int = 1,
    start: float | None = None,
    pov: str = DEFAULT_POV,
) -> Clip:
    cuts = plan_from(
        analysis, hook_start(analysis) if start is None else start, target_len, bars_per_cut
    )
    cues = lyric_cues(analysis.get("lyrics") or [], cuts)

    def overlay(workdir: Path, fontfile: Path | None) -> str:
        filters = drawtext_block(
            pov, workdir, "pov", 0.14, POV_FONTSIZE, wrap=24, fontfile=fontfile
        )
        for k, cue in enumerate(cues):
            filters += drawtext_block(
                cue.text,
                workdir,
                f"lyric{k}",
                0.62,
                LYRIC_FONTSIZE,
                enable=f"between(n,{cue.first},{cue.last})",
                fontfile=fontfile,
            )
        return ",".join(filters)

    lyrics = [{"first_frame": c.first, "last_frame": c.last, "text": c.text} for c in cues]
    return Clip(NAME, cuts, overlay, info={"pov": pov, "lyrics": lyrics})
