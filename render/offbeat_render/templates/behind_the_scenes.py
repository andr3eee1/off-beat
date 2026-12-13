"""Template behind_the_scenes: footage with a short caption on every shot.

Shots are longer than elsewhere (`bars_per_cut` downbeats, 2 by default), so
videos have time to play. A "BEHIND THE SCENES" label and a blinking REC dot
stay on screen; each shot's caption shows exactly on that shot's frames. The
default captions fit studio footage and live footage alike.

By default the clip starts at the first verse (the quieter part), else the
hook, else the track start.
"""

from __future__ import annotations

from itertools import pairwise
from pathlib import Path

from offbeat_render.templates import Clip
from offbeat_render.text import LOWER, drawtext_block
from offbeat_render.timeline import HEIGHT, ClipPlan, plan_from

NAME = "behind_the_scenes"
LABEL = "BEHIND THE SCENES"
DEFAULT_CAPTIONS = [
    "the crew",
    "this part though",
    "one more time",
    "where it all started",
    "turn it up",
    "no days off",
    "for the ones who stayed",
    "every single time",
]
LABEL_FONTSIZE = 52
CAPTION_FONTSIZE = 68
REC_SIZE = 36


def default_start(analysis: dict) -> float:
    for s in sorted(analysis.get("sections") or [], key=lambda s: s["start"]):
        if s.get("label") == "verse":
            return float(s["start"])
    return float((analysis.get("hook") or {}).get("start", 0.0))


def shot_captions(clip: ClipPlan, captions: list[str] | None) -> list[tuple[int, int, str]]:
    """(first_frame, last_frame, text) for each shot, captions cycled."""
    texts = [" ".join(c.split()) for c in captions or [] if c.strip()] or DEFAULT_CAPTIONS
    return [(a, b - 1, texts[k % len(texts)]) for k, (a, b) in enumerate(pairwise(clip.frames))]


def plan(
    analysis: dict,
    target_len: float = 12.0,
    bars_per_cut: int = 2,
    start: float | None = None,
    captions: list[str] | None = None,
) -> Clip:
    cuts = plan_from(
        analysis, default_start(analysis) if start is None else start, target_len, bars_per_cut
    )
    shown = shot_captions(cuts, captions)

    def overlay(workdir: Path, fontfile: Path | None) -> str:
        half = cuts.fps // 2
        filters = [
            f"drawbox=x=70:y={round(HEIGHT * 0.08) - REC_SIZE // 2}:w={REC_SIZE}:h={REC_SIZE}"
            f":color=red@0.9:t=fill:enable='lt(mod(n,{2 * half}),{half})'"
        ]
        filters += drawtext_block(
            LABEL, workdir, "label", 0.08, LABEL_FONTSIZE, wrap=24, fontfile=fontfile
        )
        for k, (first, last, text) in enumerate(shown):
            filters += drawtext_block(
                text,
                workdir,
                f"caption{k}",
                LOWER,
                CAPTION_FONTSIZE,
                enable=f"between(n,{first},{last})",
                wrap=20,
                fontfile=fontfile,
            )
        return ",".join(filters)

    info = {"captions": [{"first_frame": a, "last_frame": b, "text": t} for a, b, t in shown]}
    return Clip(NAME, cuts, overlay, info=info)
