"""CLI: python -m offbeat_audio track.mp3 -o analysis.json [--clicks clicks.wav]"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from offbeat_audio.analyze import analyze, click_mix, load


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="offbeat_audio", description="Analyze a track into audio_analysis JSON."
    )
    parser.add_argument("audio", type=Path, help="input audio file (.mp3 / .wav)")
    parser.add_argument("-o", "--out", type=Path, help="output JSON path (default: stdout)")
    parser.add_argument(
        "--clicks", type=Path, help="also write a WAV of the track with beat/downbeat clicks"
    )
    args = parser.parse_args(argv)

    if not args.audio.is_file():
        parser.error(f"audio file not found: {args.audio}")

    t0 = time.perf_counter()
    y, sr = load(args.audio)
    result = analyze(y, sr)
    elapsed = time.perf_counter() - t0

    text = json.dumps(result, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n")
    else:
        sys.stdout.write(text + "\n")

    if args.clicks:
        import soundfile as sf

        sf.write(args.clicks, click_mix(y, sr, result["beats"], result["downbeats"]), sr)

    print(
        f"{args.audio.name}: {result['duration_sec']}s, {result['bpm']} bpm, "
        f"{len(result['beats'])} beats, {len(result['downbeats'])} downbeats "
        f"in {elapsed:.1f}s",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
