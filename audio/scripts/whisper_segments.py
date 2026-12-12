"""Dump raw Whisper segments with the signals the hallucination filter uses.

Usage (from audio/): uv run --extra lyrics python -m scripts.whisper_segments <audio> [model]
Shows what offbeat_audio.lyrics keeps (+) and drops (-) before line grouping.
"""

from __future__ import annotations

import sys

import librosa
import numpy as np
from offbeat_audio.lyrics import (
    DEFAULT_MODEL,
    WHISPER_SR,
    _gpu_available,
    _load_model,
    drop_segment,
)


def main(audio: str, model: str) -> None:
    y, _ = librosa.load(audio, sr=WHISPER_SR, mono=True)
    device = "cuda" if _gpu_available() else "cpu"
    segments, info = _load_model(model, device).transcribe(
        np.ascontiguousarray(y, dtype=np.float32),
        language_detection_segments=4,
        word_timestamps=True,
        beam_size=5,
        condition_on_previous_text=False,
        temperature=0.0,
    )
    print(f"language {info.language} p={info.language_probability:.2f} model {model} on {device}")
    for s in segments:
        drop = drop_segment(s.no_speech_prob, s.compression_ratio, s.avg_logprob, s.text)
        print(
            f"{'-' if drop else '+'} {s.start:7.2f}-{s.end:7.2f} nsp={s.no_speech_prob:.2f} "
            f"cr={s.compression_ratio:.2f} lp={s.avg_logprob:+.2f}  {s.text.strip()}"
        )


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else DEFAULT_MODEL)
