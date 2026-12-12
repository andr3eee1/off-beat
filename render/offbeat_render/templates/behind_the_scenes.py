"""Template behind_the_scenes: artist footage with a short caption on every shot.

Shots are longer than in the other templates (`bars_per_cut` downbeats each,
2 by default), so video clips have time to play. Media are reordered so videos
and photos alternate, starting with a video, and the clip still works with only
photos or only videos. A "BEHIND THE SCENES" label and a blinking REC dot stay
on screen; each shot gets its own caption, shown exactly on that shot's frames,
so the caption changes on the same frame as the cut.

The clip starts on the downbeat at or before the first verse (the quieter part,
fits studio footage), else the hook, else the track start.
"""

from __future__ import annotations

import tempfile
from bisect import bisect_right
from itertools import pairwise, zip_longest
from pathlib import Path

from offbeat_render.pipeline import (
    HEIGHT,
    ClipPlan,
    Shot,
    as_shot,
    is_image,
    plan_cuts,
    render_clip,
)
from offbeat_render.text import drawtext_block

NAME = "behind_the_scenes"
LABEL = "BEHIND THE SCENES"
DEFAULT_CAPTIONS = [
    "day 1 in the studio",
    "take 14. still not it",
    "3am and the beat finally hit",
    "writing the hook",
    "first time hearing it loud",
    "the crew",
    "one more take",
    "mixing till sunrise",
]
LABEL_FONTSIZE = 52
CAPTION_FONTSIZE = 72
REC_SIZE = 36


def clip_start(analysis: dict) -> float:
    """First verse start, else the hook start, else the track start."""
    for s in sorted(analysis.get("sections") or [], key=lambda s: s["start"]):
        if s.get("label") == "verse":
            return float(s["start"])
    hook = analysis.get("hook") or {}
    return float(hook.get("start", 0.0))


def plan(
    analysis: dict,
    target_len: float = 12.0,
    bars_per_cut: int = 2,
    start: float | None = None,
) -> ClipPlan:
    """Cuts every `bars_per_cut` downbeats, from the downbeat at or before `start`.

    `start` defaults to `clip_start`.
    """
    bars = sorted(set(analysis["downbeats"]))
    t = clip_start(analysis) if start is None else start
    i = max(0, bisect_right(bars, t + 1e-6) - 1)
    try:
        return plan_cuts(bars, start=bars[i], target_len=target_len, bars_per_cut=bars_per_cut)
    except ValueError:
        # not enough downbeats after the start: fall back to the start of the track
        return plan_cuts(bars, target_len=target_len, bars_per_cut=bars_per_cut)


def order_media(media: list[Path | Shot]) -> list[Path | Shot]:
    """Videos and photos alternating, video first; order within each kind is kept."""
    videos = [m for m in media if not is_image(as_shot(m).path)]
    photos = [m for m in media if is_image(as_shot(m).path)]
    return [m for pair in zip_longest(videos, photos) for m in pair if m is not None]


def shot_captions(clip: ClipPlan, captions: list[str]) -> list[tuple[int, int, str]]:
    """(first_frame, last_frame, text) for each shot, captions cycled."""
    texts = [" ".join(c.split()) for c in captions if c.strip()] or DEFAULT_CAPTIONS
    return [(a, b - 1, texts[k % len(texts)]) for k, (a, b) in enumerate(pairwise(clip.frames))]


def overlay(
    clip: ClipPlan,
    workdir: Path,
    captions: list[str] | None = None,
    fontfile: Path | None = None,
) -> str:
    """drawtext/drawbox chain: label + blinking REC dot, one caption per shot."""
    half = clip.fps // 2
    filters = [
        f"drawbox=x=70:y={round(HEIGHT * 0.08) - REC_SIZE // 2}:w={REC_SIZE}:h={REC_SIZE}"
        f":color=red@0.9:t=fill:enable='lt(mod(n,{2 * half}),{half})'"
    ]
    filters += drawtext_block(
        LABEL, workdir, "label", 0.08, LABEL_FONTSIZE, wrap=24, fontfile=fontfile
    )
    for k, (first, last, text) in enumerate(shot_captions(clip, captions or DEFAULT_CAPTIONS)):
        filters += drawtext_block(
            text,
            workdir,
            f"caption{k}",
            0.78,
            CAPTION_FONTSIZE,
            enable=f"between(n,{first},{last})",
            wrap=20,
            fontfile=fontfile,
        )
    return ",".join(filters)


def render(
    analysis: dict,
    audio: Path,
    media: list[Path],
    out: Path,
    target_len: float = 12.0,
    bars_per_cut: int = 2,
    captions: list[str] | None = None,
    fontfile: Path | None = None,
    threads: int | None = None,
    start: float | None = None,
) -> dict:
    """Render one behind_the_scenes clip and return the render summary."""
    clip = plan(analysis, target_len=target_len, bars_per_cut=bars_per_cut, start=start)
    shots = order_media(list(media))
    with tempfile.TemporaryDirectory(prefix="offbeat_text_") as tmp:
        chain = overlay(clip, Path(tmp), captions=captions, fontfile=fontfile)
        result = render_clip(clip, audio, shots, out, overlay=chain, threads=threads)
    result["template"] = NAME
    result["captions"] = [
        {"first_frame": a, "last_frame": b, "text": t}
        for a, b, t in shot_captions(clip, captions or DEFAULT_CAPTIONS)
    ]
    return result
