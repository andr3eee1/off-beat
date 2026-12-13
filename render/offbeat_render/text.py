"""On-screen text for clips, built as ffmpeg drawtext filters.

Text is written to files and passed with `textfile=` and `expansion=none`, so
lyrics can contain quotes, colons, commas or `%` without any filter escaping.
Each wrapped line is its own drawtext so every line is centred on its own.

Text is drawn in a bold font that ships with render (Poppins ExtraBold, SIL
Open Font License, see fonts/OFL.txt) with a dark outline and a soft shadow,
no box, so it reads on bright and dark footage alike. Lyrics and captions sit
in the lower part of the picture, and never lower than `SAFE_BOTTOM`: below
that TikTok, Reels and Shorts draw their own caption, music and buttons.
"""

from __future__ import annotations

import os
import sys
import textwrap
from dataclasses import dataclass, field, replace
from pathlib import Path

from offbeat_render.timeline import HEIGHT, ClipPlan

FONT = "Sans:style=Bold"  # fallback when the bundled font file is missing
FONT_FILE = Path(__file__).parent / "fonts" / "Poppins-ExtraBold.ttf"
SAFE_BOTTOM = 0.78  # no text below this (0-1 of height): the platforms' own UI is there
LOWER = 0.70  # centre of lyrics and captions (0-1 of height)
# drawtext looks `FONT` up through fontconfig, which has no config on Windows
# (and setting FONTCONFIG_FILE crashes some Windows builds), so there we pass a
# bold font file that ships with the OS instead
WINDOWS_FONTS = ["arialbd.ttf", "segoeuib.ttf", "verdanab.ttf", "tahomabd.ttf"]
FONTFILE_ENV = "OFFBEAT_FONTFILE"


def default_fontfile(platform: str = sys.platform, env: dict | None = None) -> Path | None:
    """Font file to use when the caller gives none; None means look `FONT` up by name.

    `OFFBEAT_FONTFILE` wins everywhere, then the bundled `FONT_FILE`. Without it,
    on Windows the first bold system font that exists is used, elsewhere
    fontconfig finds `FONT`.
    """
    env = os.environ if env is None else env
    if env.get(FONTFILE_ENV):
        return Path(env[FONTFILE_ENV])
    if FONT_FILE.is_file():
        return FONT_FILE
    if platform != "win32":
        return None
    fonts = Path(env.get("WINDIR") or env.get("SystemRoot") or "C:/Windows") / "Fonts"
    for name in WINDOWS_FONTS:
        if (fonts / name).is_file():
            return fonts / name
    raise RuntimeError(f"no font for on-screen text in {fonts}; set {FONTFILE_ENV} to a .ttf file")


@dataclass(frozen=True)
class Cue:
    """Text shown on frames [first, last] of the clip (inclusive)."""

    first: int
    last: int
    text: str
    # the source line's start and end in the track (seconds), before clipping
    start: float = field(default=0.0, compare=False)
    end: float = field(default=0.0, compare=False)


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
                cues[-1] = replace(prev, last=first - 1)
        cues.append(Cue(first, end - 1, text, float(line["start"]), float(line["end"])))
    return cues


def _quote(value: str) -> str:
    """Quote a drawtext option value for -filter_complex.

    The graph parser strips the quotes (keeping backslashes inside them), then the
    option parser still splits on ':', so ':' and '\\' are escaped for that level.
    """
    if "'" in value:
        raise ValueError(f"unsupported character in filter value: {value!r}")
    return "'" + value.replace("\\", "\\\\").replace(":", "\\:") + "'"


def line_step(fontsize: int) -> int:
    """Vertical distance between two wrapped lines."""
    return round(fontsize * 1.35)


def block_top(n_lines: int, y_center: float, fontsize: int) -> int:
    """y of the first of `n_lines` lines centred around `y_center` (0-1 of height).

    A block that would reach below `SAFE_BOTTOM` moves up until it ends there.
    """
    step = line_step(fontsize)
    top = round(HEIGHT * y_center - step * n_lines / 2)
    return min(top, round(HEIGHT * SAFE_BOTTOM) - step * n_lines)


def drawtext_line(
    text: str,
    path: Path,
    y: int,
    fontsize: int,
    x: str = "(w-text_w)/2",
    color: str = "white",
    enable: str | None = None,
    fontfile: Path | None = None,
) -> str:
    """One drawtext filter drawing `text` (written to `path`) at (x, y)."""
    path.write_text(text, encoding="utf-8")
    fontfile = Path(fontfile) if fontfile else default_fontfile()
    font = f"fontfile={_quote(fontfile.as_posix())}" if fontfile else f"font={_quote(FONT)}"
    opts = [
        font,
        f"textfile={_quote(str(path))}",
        "expansion=none",
        f"fontsize={fontsize}",
        f"fontcolor={color}",
        f"borderw={max(3, fontsize // 12)}",
        "bordercolor=black@0.85",
        "shadowx=0",
        f"shadowy={max(2, fontsize // 16)}",
        "shadowcolor=black@0.45",
        f"x={x}",
        f"y={y}",
    ]
    if enable:
        opts.append(f"enable={_quote(enable)}")
    return "drawtext=" + ":".join(opts)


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
    lines = textwrap.wrap(text, width=wrap, break_on_hyphens=False) or [text]
    top = block_top(len(lines), y_center, fontsize)
    return [
        drawtext_line(
            line,
            workdir / f"{name}_{i}.txt",
            top + i * line_step(fontsize),
            fontsize,
            enable=enable,
            fontfile=fontfile,
        )
        for i, line in enumerate(lines)
    ]
