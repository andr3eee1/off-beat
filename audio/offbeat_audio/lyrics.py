"""Timestamped lyrics with faster-whisper: word timestamps grouped into lines."""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass

import librosa
import numpy as np

WHISPER_SR = 16000
DEFAULT_MODEL = os.environ.get("OFFBEAT_WHISPER_MODEL", "small")

# Line breaking. Sung lines are separated by breaths; a long gap always starts a new line.
LINE_GAP_SEC = 0.6
# Inside a continuous phrase, break at a shorter pause once the line is already long enough.
SOFT_GAP_SEC = 0.25
SOFT_MIN_WORDS = 5
MAX_LINE_WORDS = 10
MAX_LINE_SEC = 6.0
# Whisper stretches the last word of a phrase across the following instrumental.
MAX_WORD_SEC = 1.5
MIN_WORD_PROB = 0.15
MAX_COMPRESSION_RATIO = 2.4
MAX_NO_SPEECH_PROB = 0.8

# Common Whisper hallucinations on instrumental parts (YouTube subtitle boilerplate).
HALLUCINATIONS = re.compile(
    r"(thanks? (you )?for watching|subtitles? by|subscribe|amara\.org|♪)", re.IGNORECASE
)


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str
    prob: float = 1.0


def _r(x: float) -> float:
    return round(float(x), 3)


def is_hallucinated_segment(
    no_speech_prob: float, compression_ratio: float, logprob: float
) -> bool:
    """Whisper's own signals for text invented over music: a repetition loop (text that
    compresses too well) or a window it is fairly sure holds no voice."""
    return (
        compression_ratio > MAX_COMPRESSION_RATIO
        or no_speech_prob > MAX_NO_SPEECH_PROB
        or (no_speech_prob > 0.6 and logprob < -1.0)
    )


def clean_words(words: list[Word]) -> list[Word]:
    """Drop empty / low-confidence / boilerplate words and cap stretched durations."""
    out: list[Word] = []
    for w in words:
        text = w.text.strip()
        if not text or w.prob < MIN_WORD_PROB or w.end < w.start:
            continue
        if not re.search(r"\w", text):
            continue
        end = min(w.end, w.start + MAX_WORD_SEC)
        if out and w.start < out[-1].start:
            continue
        out.append(Word(w.start, end, text, w.prob))
    return out


def group_lines(words: list[Word], segment_starts: set[float] | None = None) -> list[dict]:
    """Group words into lyric lines of {start, end, text}.

    A new line starts at a long pause, at a Whisper segment start, at a shorter pause
    once the current line has SOFT_MIN_WORDS words, or when the line is too long.
    """
    segment_starts = segment_starts or set()
    lines: list[list[Word]] = []
    for w in words:
        cur = lines[-1] if lines else None
        if cur is None:
            lines.append([w])
            continue
        gap = w.start - cur[-1].end
        new_line = (
            gap >= LINE_GAP_SEC
            or (w.start in segment_starts and len(cur) >= 2)
            or (gap >= SOFT_GAP_SEC and len(cur) >= SOFT_MIN_WORDS)
            or len(cur) >= MAX_LINE_WORDS
            or w.end - cur[0].start > MAX_LINE_SEC
        )
        if new_line:
            lines.append([w])
        else:
            cur.append(w)

    result = []
    for line in lines:
        text = " ".join(w.text.strip() for w in line)
        text = re.sub(r"\s+([,.!?;:])", r"\1", text)
        if HALLUCINATIONS.search(text):
            continue
        result.append({"start": _r(line[0].start), "end": _r(line[-1].end), "text": text})
    return result


_MODELS: dict[str, object] = {}


def _load_model(name: str):
    if name not in _MODELS:
        from faster_whisper import WhisperModel

        try:
            import ctranslate2

            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:
            device = "cpu"
        compute = "float16" if device == "cuda" else "int8"
        _MODELS[name] = WhisperModel(name, device=device, compute_type=compute)
    return _MODELS[name]


def transcribe_words(
    y: np.ndarray, sr: int, model: str = DEFAULT_MODEL, language: str | None = None
) -> tuple[list[Word], set[float]]:
    """Run Whisper with word timestamps. Returns (words, segment start times)."""
    audio = y if sr == WHISPER_SR else librosa.resample(y, orig_sr=sr, target_sr=WHISPER_SR)
    audio = np.ascontiguousarray(audio, dtype=np.float32)
    segments, _info = _load_model(model).transcribe(
        audio,
        language=language,
        # Intros are often instrumental; look past the first window to pick the language.
        language_detection_segments=4,
        word_timestamps=True,
        beam_size=5,
        # Music makes Whisper loop on its own previous text; decode each window fresh.
        condition_on_previous_text=False,
        # No temperature fallback: on instrumentals it re-decodes every window several
        # times (~5x slower) and still hallucinates. Bad segments are dropped below.
        temperature=0.0,
    )
    words: list[Word] = []
    starts: set[float] = set()
    for seg in segments:
        if is_hallucinated_segment(seg.no_speech_prob, seg.compression_ratio, seg.avg_logprob):
            continue
        seg_words = seg.words or []
        if seg_words:
            starts.add(float(seg_words[0].start))
        for w in seg_words:
            words.append(Word(float(w.start), float(w.end), w.word, float(w.probability)))
    return words, starts


def extract_lyrics(
    y: np.ndarray, sr: int, model: str = DEFAULT_MODEL, language: str | None = None
) -> list[dict]:
    """Line-level lyrics. Returns [] (with a warning) if Whisper is unavailable or fails."""
    if len(y) == 0 or not np.any(np.abs(y) > 1e-4):
        return []
    try:
        words, starts = transcribe_words(y, sr, model=model, language=language)
    except ImportError:
        print(
            "lyrics skipped: faster-whisper not installed (uv sync --extra lyrics)",
            file=sys.stderr,
        )
        return []
    except Exception as exc:  # model download / decode failure must not kill the analysis
        print(f"lyrics skipped: {type(exc).__name__}: {exc}", file=sys.stderr)
        return []
    duration = len(y) / sr
    lines = group_lines(clean_words(words), starts)
    return [{**ln, "end": _r(min(ln["end"], duration))} for ln in lines if ln["start"] < duration]
