"""On-screen text for clips, built as ffmpeg drawtext filters.

Text is written to files and passed with `textfile=` and `expansion=none`, so
lyrics can contain quotes, colons, commas or `%` without any filter escaping.
Each wrapped line is its own drawtext so every line is centred on its own.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path

from offbeat_render.pipeline import HEIGHT, ClipPlan

FONT = "Sans:style=Bold"


@dataclass(frozen=True)
class Cue:
    """Text shown on frames [first, last] of the clip (inclusive)."""

    first: int
    last: int
    text: str


def lyric_cues(lyrics: list[dict], plan: ClipPlan) -> list[Cue]:
    """Lyric lines that overlap the clip, as frame ranges relative to the clip start.

    Frames use the same rounding as the cuts, so a line starting exactly on a
    downbeat appears on the same frame as that cut. Overlapping lines are trimmed
    so only one is on screen at a time.
    """
    cues: list[Cue] = []
    for line in sorted(lyrics, key=lambda x: x["start"]):
        text = " ".join(str(line.get("text", "")).split())
        if not text:
            continue
        first = max(0, round((line["start"] - plan.start) * plan.fps))
        end = min(plan.total_frames, round((line["end"] - plan.start) * plan.fps))
        if end <= first:
            continue
        if cues and cues[-1].last >= first:
            prev = cues[-1]
            if first <= prev.first:
                cues.pop()
            else:
                cues[-1] = Cue(prev.first, first - 1, prev.text)
        cues.append(Cue(first, end - 1, text))
    return cues


def _quote(value: str) -> str:
    """Quote a drawtext option value for -filter_complex.

    The graph parser strips the quotes (keeping backslashes inside them), then the
    option parser still splits on ':', so ':' and '\\' are escaped for that level.
    """
    if "'" in value:
        raise ValueError(f"unsupported character in filter value: {value!r}")
    return "'" + value.replace("\\", "\\\\").replace(":", "\\:") + "'"


def drawtext_block(
    text: str,
    workdir: Path,
    name: str,
    y_center: float,
    fontsize: int,
    enable: str | None = None,
    wrap: int = 18,
    fontfile: Path | None = None,
) -> list[str]:
    """drawtext filters for `text`, wrapped and centred around `y_center` (0-1 of height)."""
    lines = textwrap.wrap(text, width=wrap) or [text]
    step = round(fontsize * 1.35)
    top = round(HEIGHT * y_center - step * len(lines) / 2)
    font = f"fontfile={_quote(str(fontfile))}" if fontfile else f"font={_quote(FONT)}"
    filters = []
    for i, line in enumerate(lines):
        path = workdir / f"{name}_{i}.txt"
        path.write_text(line, encoding="utf-8")
        opts = [
            font,
            f"textfile={_quote(str(path))}",
            "expansion=none",
            f"fontsize={fontsize}",
            "fontcolor=white",
            "borderw=4",
            "bordercolor=black",
            "box=1",
            "boxcolor=black@0.55",
            f"boxborderw={fontsize // 4}",
            "x=(w-text_w)/2",
            f"y={top + i * step}",
        ]
        if enable:
            opts.append(f"enable={_quote(enable)}")
        filters.append("drawtext=" + ":".join(opts))
    return filters
