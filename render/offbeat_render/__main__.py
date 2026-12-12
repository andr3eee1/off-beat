"""CLI: python -m offbeat_render analysis.json track.mp3 photo1.jpg [clip.mp4 ...] -o clip.mp4

With --batch, -o is a directory and the whole job's 10+ clips render in parallel.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from offbeat_render.batch import render_batch
from offbeat_render.pipeline import plan_cuts, render_clip
from offbeat_render.templates import (
    behind_the_scenes,
    drop_transition,
    karaoke,
    photo_dump,
    pov_lyrics,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="offbeat_render", description="Render one 9:16 clip cut on downbeats."
    )
    parser.add_argument("analysis", type=Path, help="audio_analysis JSON")
    parser.add_argument("audio", type=Path, help="track (.mp3 / .wav)")
    parser.add_argument("media", type=Path, nargs="+", help="photos or video clips")
    parser.add_argument(
        "-o", "--out", type=Path, required=True, help="output MP4 (directory with --batch)"
    )
    parser.add_argument(
        "--batch", action="store_true", help="render the default 10+ clips in parallel"
    )
    parser.add_argument("--workers", type=int, help="clips rendered at once (--batch)")
    parser.add_argument(
        "--media-tags",
        type=Path,
        help="media tags JSON (contracts/media_tags.schema.json): who each upload shows (--batch)",
    )
    parser.add_argument("--start", type=float, help="clip start in seconds (snaps to a downbeat)")
    parser.add_argument("--length", type=float, default=12.0, help="target length in seconds")
    parser.add_argument("--bars-per-cut", type=int, default=1, help="downbeats per segment")
    parser.add_argument(
        "--template",
        choices=[
            "base",
            "pov_lyrics",
            "photo_dump",
            "drop_transition",
            "karaoke",
            "behind_the_scenes",
        ],
        default="base",
        help="clip template",
    )
    parser.add_argument("--pov", default=pov_lyrics.DEFAULT_POV, help="POV caption (pov_lyrics)")
    parser.add_argument(
        "--beats-per-photo", type=int, default=1, help="beats per photo (photo_dump)"
    )
    parser.add_argument(
        "--build", type=float, help="seconds of build-up before the drop (drop_transition)"
    )
    parser.add_argument(
        "--caption",
        action="append",
        dest="captions",
        help="caption for the next shot, repeat for more (behind_the_scenes)",
    )
    parser.add_argument("--fontfile", type=Path, help="TTF/OTF font for on-screen text")
    args = parser.parse_args(argv)

    tags_file = [args.media_tags] if args.media_tags else []
    for p in [args.analysis, args.audio, *args.media, *tags_file]:
        if not p.is_file():
            parser.error(f"file not found: {p}")

    analysis = json.loads(args.analysis.read_text())
    t0 = time.perf_counter()
    if args.batch:
        result = render_batch(
            analysis,
            args.audio,
            args.media,
            args.out,
            workers=args.workers,
            fontfile=args.fontfile,
            tags=json.loads(args.media_tags.read_text()) if args.media_tags else None,
        )
    elif args.template == "pov_lyrics":
        result = pov_lyrics.render(
            analysis,
            args.audio,
            args.media,
            args.out,
            target_len=args.length,
            pov=args.pov,
            fontfile=args.fontfile,
        )
    elif args.template == "karaoke":
        result = karaoke.render(
            analysis,
            args.audio,
            args.media,
            args.out,
            target_len=args.length,
            fontfile=args.fontfile,
        )
    elif args.template == "behind_the_scenes":
        result = behind_the_scenes.render(
            analysis,
            args.audio,
            args.media,
            args.out,
            target_len=args.length,
            captions=args.captions,
            fontfile=args.fontfile,
        )
    elif args.template == "photo_dump":
        result = photo_dump.render(
            analysis,
            args.audio,
            args.media,
            args.out,
            target_len=args.length,
            beats_per_photo=args.beats_per_photo,
        )
    elif args.template == "drop_transition":
        result = drop_transition.render(
            analysis,
            args.audio,
            args.media,
            args.out,
            target_len=args.length,
            build=args.build,
        )
    else:
        plan = plan_cuts(
            analysis["downbeats"],
            start=args.start,
            target_len=args.length,
            bars_per_cut=args.bars_per_cut,
        )
        result = render_clip(plan, args.audio, args.media, args.out)
    result["render_sec"] = round(time.perf_counter() - t0, 2)
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
