"""CLI: python -m offbeat_render analysis.json track.mp3 photo1.jpg [clip.mp4 ...] -o clip.mp4

With --batch, -o is a directory and the job's 10+ clips render in parallel.
Without it, one clip of --template renders to -o.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from offbeat_render.batch import render_batch, render_jobs
from offbeat_render.planner import ClipJob
from offbeat_render.templates import registry
from offbeat_render.templates.pov_lyrics import DEFAULT_POV


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="offbeat_render", description="Render 9:16 clips cut on downbeats."
    )
    p.add_argument("analysis", type=Path, help="audio_analysis JSON")
    p.add_argument("audio", type=Path, help="track (.mp3 / .wav)")
    p.add_argument("media", type=Path, nargs="+", help="photos or videos")
    p.add_argument(
        "-o", "--out", type=Path, required=True, help="output MP4 (directory with --batch)"
    )
    p.add_argument("--batch", action="store_true", help="render the default 10+ clips in parallel")
    p.add_argument("--workers", type=int, help="clips rendered at once")
    p.add_argument(
        "--media-tags",
        type=Path,
        help="media tags JSON (contracts/media_tags.schema.json): who each upload shows "
        "and its member views; view paths are relative to this file's folder",
    )
    p.add_argument(
        "--poster",
        type=Path,
        help="image every clip ends on (release artwork, tour poster), from a downbeat",
    )
    p.add_argument(
        "--no-subtitles",
        action="store_true",
        help="no lyric text in any clip, even if the analysis has lyrics; "
        "POV and behind-the-scenes captions stay",
    )
    p.add_argument("--template", choices=sorted(registry()), default="base", help="clip template")
    p.add_argument("--start", type=float, help="clip start in seconds (snaps to a downbeat)")
    p.add_argument("--length", type=float, default=12.0, help="target length in seconds")
    p.add_argument("--bars-per-cut", type=int, help="downbeats per segment")
    p.add_argument("--pov", default=DEFAULT_POV, help="POV caption (pov_lyrics)")
    p.add_argument(
        "--beats-per-photo", type=int, help="beats per photo (photo_dump); default: from the tempo"
    )
    p.add_argument("--build", type=float, help="seconds of build-up before the drop")
    p.add_argument(
        "--caption",
        action="append",
        dest="captions",
        help="caption for the next shot, repeat for more (behind_the_scenes)",
    )
    p.add_argument("--fontfile", type=Path, help="TTF/OTF font for on-screen text")
    args = p.parse_args(argv)

    tags_file = [args.media_tags] if args.media_tags else []
    poster_file = [args.poster] if args.poster else []
    for f in [args.analysis, args.audio, *args.media, *tags_file, *poster_file]:
        if not f.is_file():
            p.error(f"file not found: {f}")
    analysis = json.loads(args.analysis.read_text())
    if args.no_subtitles:
        # the clips are planned as for a track without lyrics: no lyric text,
        # and the karaoke slot becomes another kind of clip
        analysis = {**analysis, "lyrics": []}
    tags = json.loads(args.media_tags.read_text()) if args.media_tags else None
    tags_dir = args.media_tags.parent if args.media_tags else None

    t0 = time.perf_counter()
    if args.batch:
        result = render_batch(
            analysis,
            args.audio,
            args.media,
            args.out,
            workers=args.workers,
            fontfile=args.fontfile,
            tags=tags,
            tags_dir=tags_dir,
            poster=args.poster,
        )
    else:
        options = {
            "target_len": args.length,
            "start": args.start,
            "pov": args.pov,
            "beats_per_photo": args.beats_per_photo,
            "build": args.build,
            "captions": args.captions,
        }
        if args.bars_per_cut:
            options["bars_per_cut"] = args.bars_per_cut
        job = ClipJob(args.out.stem, args.template, options)
        (result,) = render_jobs(
            analysis,
            args.audio,
            args.media,
            [job],
            {job.name: args.out},
            1,
            args.fontfile,
            tags,
            tags_dir,
            args.poster,
        )
        if "error" in result:
            sys.stderr.write(result["error"] + "\n")
            return 1
    result["render_sec"] = round(time.perf_counter() - t0, 2)
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
