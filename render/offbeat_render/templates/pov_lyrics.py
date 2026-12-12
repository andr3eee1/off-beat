"""Template pov_lyrics: a "POV: ..." caption on top, the current lyric line below.

The clip starts on the downbeat at or just before the first lyric of the hook,
cuts on downbeats like every clip, and shows each lyric line exactly on the
frames it is sung (see `text.lyric_cues`).
"""

from __future__ import annotations

import tempfile
from bisect import bisect_right
from pathlib import Path

from offbeat_render.pipeline import ClipPlan, plan_cuts, render_clip
from offbeat_render.text import drawtext_block, lyric_cues

NAME = "pov_lyrics"
DEFAULT_POV = "POV: this song is stuck in your head"
POV_FONTSIZE = 64
LYRIC_FONTSIZE = 84


def clip_start(analysis: dict) -> float:
    """First lyric inside the hook, else the hook start, else the first lyric."""
    hook = analysis.get("hook") or {}
    lyrics = sorted(analysis.get("lyrics") or [], key=lambda x: x["start"])
    if hook:
        in_hook = [ly["start"] for ly in lyrics if hook["start"] <= ly["start"] < hook["end"]]
        return in_hook[0] if in_hook else hook["start"]
    if lyrics:
        return lyrics[0]["start"]
    return 0.0


def plan(
    analysis: dict,
    target_len: float = 12.0,
    bars_per_cut: int = 1,
    start: float | None = None,
) -> ClipPlan:
    """Cuts from the downbeat at or before `start` (default `clip_start`), so no line is cut off."""
    bars = sorted(set(analysis["downbeats"]))
    t = clip_start(analysis) if start is None else start
    i = max(0, bisect_right(bars, t + 1e-6) - 1)
    try:
        return plan_cuts(bars, start=bars[i], target_len=target_len, bars_per_cut=bars_per_cut)
    except ValueError:
        # not enough downbeats after the hook: fall back to the start of the track
        return plan_cuts(bars, target_len=target_len, bars_per_cut=bars_per_cut)


def overlay(
    analysis: dict,
    clip: ClipPlan,
    workdir: Path,
    pov: str = DEFAULT_POV,
    fontfile: Path | None = None,
) -> str:
    """drawtext chain: POV caption for the whole clip, lyric lines on their frames."""
    filters = drawtext_block(pov, workdir, "pov", 0.14, POV_FONTSIZE, wrap=24, fontfile=fontfile)
    for k, cue in enumerate(lyric_cues(analysis.get("lyrics") or [], clip)):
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


def render(
    analysis: dict,
    audio: Path,
    media: list[Path],
    out: Path,
    target_len: float = 12.0,
    pov: str = DEFAULT_POV,
    fontfile: Path | None = None,
    threads: int | None = None,
    start: float | None = None,
) -> dict:
    """Render one pov_lyrics clip and return the render summary."""
    clip = plan(analysis, target_len=target_len, start=start)
    with tempfile.TemporaryDirectory(prefix="offbeat_text_") as tmp:
        chain = overlay(analysis, clip, Path(tmp), pov=pov, fontfile=fontfile)
        result = render_clip(clip, audio, media, out, overlay=chain, threads=threads)
    result["template"] = NAME
    result["lyrics"] = [
        {"first_frame": c.first, "last_frame": c.last, "text": c.text}
        for c in lyric_cues(analysis.get("lyrics") or [], clip)
    ]
    return result
