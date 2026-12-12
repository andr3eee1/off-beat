"""Spot-check lyric line timing in an analysis JSON without listening to the track.

Usage (from audio/): uv run --extra lyrics python -m scripts.check_lyrics <audio> <analysis.json>

For every lyric line it prints the offset to the nearest onset in the vocal band
(harmonic part, 300-3400 Hz) and the vocal-band level just before and after the
line start. A correct start sits on an onset (|offset| <= 0.3 s) with a level jump.
"""

from __future__ import annotations

import json
import sys

import librosa
import numpy as np

HOP = 256
SR = 22050


def vocal_band(y: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (frame times, vocal-band dB, vocal-band onset times)."""
    harm, _ = librosa.effects.hpss(y)
    S = np.abs(librosa.stft(harm, n_fft=2048, hop_length=HOP))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    band = S[(freqs > 300) & (freqs < 3400)]
    env = librosa.onset.onset_strength(S=librosa.amplitude_to_db(band), sr=sr, hop_length=HOP)
    onsets = librosa.onset.onset_detect(
        onset_envelope=env, sr=sr, hop_length=HOP, units="time", backtrack=True
    )
    times = librosa.frames_to_time(np.arange(band.shape[1]), sr=sr, hop_length=HOP)
    db = librosa.amplitude_to_db(band.sum(axis=0), ref=np.max)
    return times, db, onsets


def main(audio: str, analysis: str) -> None:
    with open(analysis) as f:
        d = json.load(f)
    y, sr = librosa.load(audio, sr=SR, mono=True)
    times, db, onsets = vocal_band(y, sr)
    lyrics = d.get("lyrics", [])
    print(f"duration {d.get('duration_sec')}s  lines {len(lyrics)}")
    offsets = []
    for ln in lyrics:
        s = ln["start"]
        near = float(onsets[np.argmin(np.abs(onsets - s))]) if len(onsets) else float("nan")
        offsets.append(near - s)
        pre = db[(times >= s - 0.3) & (times < s)].mean()
        post = db[(times >= s) & (times < s + 0.3)].mean()
        print(
            f"{s:7.2f}-{ln['end']:7.2f}  onset {near - s:+.2f}s  "
            f"dB {pre:5.1f} -> {post:5.1f}  {ln['text']}"
        )
    if offsets:
        off = np.abs(offsets)
        print(f"within 0.3 s of a vocal onset: {(off <= 0.3).sum()}/{len(off)}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
