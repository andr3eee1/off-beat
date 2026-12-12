"""CLI: python -m offbeat_render analysis.json track.mp3 photo1.jpg [clip.mp4 ...] -o clip.mp4"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from offbeat_render.pipeline import plan_cuts, render_clip


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="offbeat_render", description="Render one 9:16 clip cut on downbeats."
    )
    parser.add_argument("analysis", type=Path, help="audio_analysis JSON")
    parser.add_argument("audio", type=Path, help="track (.mp3 / .wav)")
    parser.add_argument("media", type=Path, nargs="+", help="photos or video clips")
    parser.add_argument("-o", "--out", type=Path, required=True, help="output MP4")
    parser.add_argument("--start", type=float, help="clip start in seconds (snaps to a downbeat)")
    parser.add_argument("--length", type=float, default=12.0, help="target length in seconds")
    parser.add_argument("--bars-per-cut", type=int, default=1, help="downbeats per segment")
    args = parser.parse_args(argv)

    for p in [args.analysis, args.audio, *args.media]:
        if not p.is_file():
            parser.error(f"file not found: {p}")

    analysis = json.loads(args.analysis.read_text())
    t0 = time.perf_counter()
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
