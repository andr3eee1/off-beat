"""Template karaoke: the current lyric line, its words turning yellow as they are sung.

The analysis only has line timestamps, so each line's time is spread over its
words by length (a long word takes longer to sing than "a"). The clip starts like
pov_lyrics, on the downbeat at or before the first lyric of the hook.

Every row of a line is drawn left-aligned in white, then the part already sung
("w1 ... wk") is drawn on top in yellow at the same x. Both use the same font
and size, so the yellow prefix covers exactly the sung words of the white row;
centring would need the row width, which drawtext only knows inside one filter.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from offbeat_render.pipeline import ClipPlan, render_clip
from offbeat_render.templates import pov_lyrics
from offbeat_render.text import Cue, block_top, drawtext_line, line_step, lyric_cues

NAME = "karaoke"
FONTSIZE = 80
WRAP = 20  # characters per row, fits 1080 - 2 * MARGIN at FONTSIZE
MARGIN = 90  # left edge of the text, px
Y_CENTER = 0.55
SUNG = "0xFFD400"


@dataclass(frozen=True)
class KaraokeLine:
    """One lyric line on frames [first, last]: rows of words and each word's first frame."""

    first: int
    last: int
    rows: list[list[str]]
    word_frames: list[list[int]]


def word_starts(start: float, end: float, words: list[str]) -> list[float]:
    """When each word starts, spreading [start, end] over the words by length."""
    weights = [len(w) + 1 for w in words]
    total = sum(weights)
    out, acc = [], 0
    for w in weights:
        out.append(start + (end - start) * acc / total)
        acc += w
    return out


def wrap_words(words: list[str], width: int = WRAP) -> list[list[str]]:
    """Greedy word wrap; a word longer than `width` gets a row of its own."""
    rows: list[list[str]] = []
    for w in words:
        if rows and len(" ".join([*rows[-1], w])) <= width:
            rows[-1].append(w)
        else:
            rows.append([w])
    return rows


def karaoke_line(cue: Cue, clip: ClipPlan) -> KaraokeLine:
    """Word frames for one cue, clamped to the frames the line is on screen."""
    words = cue.text.split()
    times = word_starts(cue.start, cue.end, words)
    frames = [min(cue.last, max(cue.first, round((t - clip.start) * clip.fps))) for t in times]
    rows = wrap_words(words)
    word_frames, i = [], 0
    for row in rows:
        word_frames.append(frames[i : i + len(row)])
        i += len(row)
    return KaraokeLine(cue.first, cue.last, rows, word_frames)


def karaoke_lines(analysis: dict, clip: ClipPlan) -> list[KaraokeLine]:
    return [karaoke_line(c, clip) for c in lyric_cues(analysis.get("lyrics") or [], clip)]


def plan(
    analysis: dict,
    target_len: float = 12.0,
    bars_per_cut: int = 1,
    start: float | None = None,
) -> ClipPlan:
    return pov_lyrics.plan(analysis, target_len=target_len, bars_per_cut=bars_per_cut, start=start)


def overlay(
    analysis: dict, clip: ClipPlan, workdir: Path, fontfile: Path | None = None
) -> str | None:
    """drawtext chain: each row in white for its line, sung prefixes in yellow on top."""
    filters = []
    step = line_step(FONTSIZE)
    for k, line in enumerate(karaoke_lines(analysis, clip)):
        top = block_top(len(line.rows), Y_CENTER, FONTSIZE)
        for r, (row, frames) in enumerate(zip(line.rows, line.word_frames, strict=True)):
            y = top + r * step
            filters.append(
                drawtext_line(
                    " ".join(row),
                    workdir / f"k{k}_r{r}.txt",
                    y,
                    FONTSIZE,
                    x=str(MARGIN),
                    enable=f"between(n,{line.first},{line.last})",
                    fontfile=fontfile,
                )
            )
            # prefix j is on from word j's start until the next word of the row starts
            for j, first in enumerate(frames):
                last = frames[j + 1] - 1 if j + 1 < len(frames) else line.last
                if last < first:
                    continue
                filters.append(
                    drawtext_line(
                        " ".join(row[: j + 1]),
                        workdir / f"k{k}_r{r}_w{j}.txt",
                        y,
                        FONTSIZE,
                        x=str(MARGIN),
                        color=SUNG,
                        box=False,
                        enable=f"between(n,{first},{last})",
                        fontfile=fontfile,
                    )
                )
    return ",".join(filters) or None


def render(
    analysis: dict,
    audio: Path,
    media: list[Path],
    out: Path,
    target_len: float = 12.0,
    fontfile: Path | None = None,
    threads: int | None = None,
    start: float | None = None,
) -> dict:
    """Render one karaoke clip and return the render summary."""
    clip = plan(analysis, target_len=target_len, start=start)
    with tempfile.TemporaryDirectory(prefix="offbeat_text_") as tmp:
        chain = overlay(analysis, clip, Path(tmp), fontfile=fontfile)
        result = render_clip(clip, audio, media, out, overlay=chain, threads=threads)
    result["template"] = NAME
    result["lyrics"] = [
        {
            "first_frame": line.first,
            "last_frame": line.last,
            "words": [
                {"first_frame": f, "text": w}
                for row, frames in zip(line.rows, line.word_frames, strict=True)
                for w, f in zip(row, frames, strict=True)
            ],
        }
        for line in karaoke_lines(analysis, clip)
    ]
    return result
