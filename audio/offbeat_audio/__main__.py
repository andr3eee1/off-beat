"""CLI: python -m offbeat_audio track.mp3 -o analysis.json [--clicks clicks.wav] [--no-lyrics]"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from offbeat_audio.analyze import analyze, click_mix, load
from offbeat_audio.lyrics import DEFAULT_MODEL


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="offbeat_audio", description="Analyze a track into audio_analysis JSON."
    )
    parser.add_argument("audio", type=Path, help="input audio file (.mp3 / .wav)")
    parser.add_argument("-o", "--out", type=Path, help="output JSON path (default: stdout)")
    parser.add_argument(
        "--clicks", type=Path, help="also write a WAV of the track with beat/downbeat clicks"
    )
    parser.add_argument("--no-lyrics", action="store_true", help="skip Whisper transcription")
    parser.add_argument(
        "--whisper-model",
        default=DEFAULT_MODEL,
        help=f"faster-whisper model (default: {DEFAULT_MODEL}, env OFFBEAT_WHISPER_MODEL)",
    )
    parser.add_argument("--language", help="lyrics language code, e.g. en (default: detect)")
    args = parser.parse_args(argv)

    if not args.audio.is_file():
        parser.error(f"audio file not found: {args.audio}")

    t0 = time.perf_counter()
    y, sr = load(args.audio)
    lyrics_model = None if args.no_lyrics else args.whisper_model
    result = analyze(y, sr, lyrics_model=lyrics_model, language=args.language)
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
        summary(args.audio.name, result, elapsed, lyrics=lyrics_model is not None), file=sys.stderr
    )
    return 0


def summary(name: str, result: dict, elapsed: float, lyrics: bool) -> str:
    """The last log line. "0 lyric lines" alone read like a failure when Whisper was off."""
    if not lyrics:
        words = "lyrics off (--no-lyrics)"
    elif result["lyrics"]:
        words = f"{len(result['lyrics'])} lyric lines"
    else:
        words = "0 lyric lines (none heard)"
    return (
        f"{name}: {result['duration_sec']}s, {result['bpm']} bpm, "
        f"{len(result['beats'])} beats, {len(result['downbeats'])} downbeats, "
        f"{words} in {elapsed:.1f}s"
    )


if __name__ == "__main__":
    raise SystemExit(main())
