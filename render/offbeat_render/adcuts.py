"""Ad cuts for SyncScout: the 30/15/6 s segments of a track as separate audio files.

Audio picks each segment so that it starts and ends on a downbeat
(`{length: {start, end}}`). This module cuts the track there, sample-accurately
(atrim, not input seeking), with two short fades so neither end clicks:

- FADE_IN (10 ms): just enough to remove the click of starting mid-waveform.
  The downbeat's attack stays audible.
- FADE_OUT (150 ms): the cut ends exactly on the next downbeat, so the music
  stops right before it. The fade turns that into a clean ending
  instead of a hard stop. It sits inside the segment, so the cut's length is still
  exactly end - start.

The codec comes from the output extension: .mp3 (default), .m4a or .wav.
mp3 and AAC add a few ms of encoder padding; .wav is exact to the sample.

CLI:
    python -m offbeat_render.adcuts track.mp3 segments.json -o cuts/
    python -m offbeat_render.adcuts track.mp3 --cut 30=12.0:42.1 --cut 6=24:30.1 -o cuts/
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from offbeat_render.ffmpeg import ffmpeg_exe

FADE_IN = 0.010
FADE_OUT = 0.150
CODECS = {
    ".mp3": ["-c:a", "libmp3lame", "-b:a", "192k"],
    ".m4a": ["-c:a", "aac", "-b:a", "192k"],
    ".wav": ["-c:a", "pcm_s16le"],
}


def _span(seg: dict | list | tuple) -> tuple[float, float]:
    start, end = (seg["start"], seg["end"]) if isinstance(seg, dict) else seg
    start, end = float(start), float(end)
    if start < 0 or end <= start:
        raise ValueError(f"bad segment {start}..{end}: need 0 <= start < end")
    return start, end


def cut_command(
    track: Path,
    start: float,
    end: float,
    out: Path,
    fade_in: float = FADE_IN,
    fade_out: float = FADE_OUT,
) -> list[str]:
    """ffmpeg command writing track[start:end] to `out` with both fades."""
    codec = CODECS.get(out.suffix.lower())
    if codec is None:
        raise ValueError(f"unsupported cut format {out.suffix!r}: use one of {sorted(CODECS)}")
    dur = end - start
    # never let the fades overlap on a very short cut
    fade_in = min(fade_in, dur / 4)
    fade_out = min(fade_out, dur / 4)
    af = (
        f"atrim=start={start:.6f}:end={end:.6f},asetpts=PTS-STARTPTS,"
        f"afade=t=in:st=0:d={fade_in:.6f},"
        f"afade=t=out:st={dur - fade_out:.6f}:d={fade_out:.6f}"
    )
    return [
        ffmpeg_exe(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(track),
        "-vn",
        "-af",
        af,
        *codec,
        str(out),
    ]


def cut_ads(
    track: Path,
    segments: dict,
    out_dir: Path,
    fmt: str = ".mp3",
    fade_in: float = FADE_IN,
    fade_out: float = FADE_OUT,
) -> dict[str, dict]:
    """Write one cut per length to `out_dir/cut_<length>s<fmt>`.

    `segments` maps a length ("30", 15, ...) to {start, end} or [start, end].
    Returns {length: {path, start, end, duration_sec}} with string keys.
    """
    track, out_dir = Path(track), Path(out_dir)
    fmt = fmt if fmt.startswith(".") else f".{fmt}"
    out_dir.mkdir(parents=True, exist_ok=True)
    result = {}
    for length, seg in segments.items():
        start, end = _span(seg)
        key = str(length).removesuffix(".0")
        out = out_dir / f"cut_{key}s{fmt}"
        proc = subprocess.run(
            cut_command(track, start, end, out, fade_in, fade_out),
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg failed on the {key}s cut: {proc.stderr.strip()[-2000:]}")
        result[key] = {
            "path": str(out),
            "start": start,
            "end": end,
            "duration_sec": round(end - start, 3),
        }
    return result


def _parse_cut(text: str) -> tuple[str, tuple[float, float]]:
    try:
        length, span = text.split("=", 1)
        start, end = span.split(":", 1)
        return length, (float(start), float(end))
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"expected LENGTH=START:END, got {text!r}") from e


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="offbeat_render.adcuts",
        description="Cut a track into its 30/15/6 s ad segments with clean fades.",
    )
    p.add_argument("track", type=Path, help="track (.mp3 / .wav)")
    p.add_argument(
        "segments",
        type=Path,
        nargs="?",
        help='JSON {"30": {"start": s, "end": e}, ...} from Audio',
    )
    p.add_argument(
        "--cut", action="append", type=_parse_cut, default=[], help="LENGTH=START:END, repeatable"
    )
    p.add_argument("-o", "--out", type=Path, required=True, help="output directory")
    p.add_argument("--format", default=".mp3", choices=sorted(CODECS), help="cut file format")
    p.add_argument("--fade-in", type=float, default=FADE_IN, help="fade-in seconds")
    p.add_argument("--fade-out", type=float, default=FADE_OUT, help="fade-out seconds")
    args = p.parse_args(argv)

    if not args.track.is_file():
        p.error(f"file not found: {args.track}")
    segments: dict = {}
    if args.segments:
        if not args.segments.is_file():
            p.error(f"file not found: {args.segments}")
        segments.update(json.loads(args.segments.read_text()))
    segments.update(dict(args.cut))
    if not segments:
        p.error("give a segments JSON or at least one --cut")
    try:
        result = cut_ads(args.track, segments, args.out, args.format, args.fade_in, args.fade_out)
    except (ValueError, RuntimeError) as e:
        sys.stderr.write(f"{e}\n")
        return 1
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
