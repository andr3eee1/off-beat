"""Timestamped lyrics with faster-whisper: word timestamps grouped into lines."""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass

import librosa
import numpy as np

WHISPER_SR = 16000
# Checked on a real song (#31): small missed a whole verse and half a chorus; medium was
# better but slower; large-v3-turbo got every line in ~23s for a 2:13 track on CPU.
# Set OFFBEAT_WHISPER_MODEL=small for a faster, smaller (480 MB vs 1.6 GB) download.
DEFAULT_MODEL = os.environ.get("OFFBEAT_WHISPER_MODEL", "large-v3-turbo")

# Line breaking. Sung lines are separated by breaths; a long gap always starts a new line.
LINE_GAP_SEC = 0.6
# Inside a continuous phrase, break at a shorter pause once the line is already long enough.
SOFT_GAP_SEC = 0.25
SOFT_MIN_WORDS = 5
# Sung lines are slow: "With the blue sky above and the sun on our skin" is 11 words in 6s.
MAX_LINE_WORDS = 12
MAX_LINE_SEC = 8.0
# Whisper stretches the last word of a phrase across the following instrumental.
MAX_WORD_SEC = 1.5
MIN_WORD_PROB = 0.15
MAX_COMPRESSION_RATIO = 2.4
# no_speech_prob alone is not enough: on real songs a sung chorus can score 0.84 with a
# confident logprob (-0.46), while one-word inventions over instrumentals ("Oh", "You")
# score ~0.87 with logprob -0.8 to -0.9. Drop only when both point to "no voice".
MAX_NO_SPEECH_PROB = 0.8
MIN_LOGPROB_IF_NO_SPEECH = -0.6

# Common Whisper hallucinations on instrumental parts (YouTube subtitle boilerplate).
# Whisper writes them in the song's language, so Romanian is covered too (#98): "mulțumim
# pentru vizionare" (thanks for watching), "abonați-vă" (subscribe), "subtitrare"
# (subtitles). [șş] / [țţ]: both the comma and the older cedilla forms, and no diacritics.
HALLUCINATIONS = re.compile(
    r"(thanks? (you )?for watching|subtitles? by|subscribe|amara\.org|♪"
    r"|pentru vizionare|abona[țţt]i|abonea[zs]|subtitr|traducerea [șşs]i adaptarea)",
    re.IGNORECASE,
)
# A whole line that is only a sound tag ("Music", "[upbeat music]") or a stock phrase.
# large-v3-turbo reports no_speech_prob 0.0 everywhere, so on instrumentals it is only
# caught here: it writes "Thank you." / "Thank you very much." / "We'll be right back."
SOUND_TAG = re.compile(
    r"^\W*((upbeat |soft |dramatic )?music( playing)?|instrumental|applause|laughter"
    r"|thank you( (very|so) much)?|we'll be right back|bye"
    # Romanian: "Aplauze", "Mulțumesc frumos", "La revedere"
    r"|aplauze|r[âa]sete|(v[ăa] )?mul[țţt]umesc( frumos)?|(v[ăa] )?mul[țţt]umim|la revedere)"
    r"\W*$",
    re.IGNORECASE,
)
# "Muzica" / "Muzică de intro" as a whole lyric line is a sound tag, but only checked on
# finished lines: Whisper can put a sung "Muzica" in a segment of its own ("Muzica A sune
# cu luna" on "Aer"), and it has to stay to join the rest of the line.
MUSIC_TAG_LINE = re.compile(r"^\W*muzic[aă]( de (intro|fundal|final))?\W*$", re.IGNORECASE)
# Whisper capitalises the start of each sentence; inside a segment a capitalised word
# usually starts a new sung line. "I" and its contractions are always capitalised.
I_WORDS = re.compile(r"^I('\w+)?\W*$")
CAPITAL_MIN_WORDS = 3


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
        or (no_speech_prob > MAX_NO_SPEECH_PROB and logprob < MIN_LOGPROB_IF_NO_SPEECH)
        or (no_speech_prob > 0.6 and logprob < -1.0)
    )


def drop_segment(
    no_speech_prob: float, compression_ratio: float, logprob: float, text: str
) -> bool:
    """Whether a whole Whisper segment is invented: by Whisper's own signals, or by its text.

    The text is checked on the whole segment, before its words are cleaned and split into
    lines: once low-confidence words are dropped, "Thank you." leaves a bare "you.", and a
    long gap can split "Să vă mulțumesc pentru / vizionare!" over two lines that no longer
    match on their own (#120).
    """
    text = text.strip()
    return (
        is_hallucinated_segment(no_speech_prob, compression_ratio, logprob)
        or bool(SOUND_TAG.match(text))
        or bool(HALLUCINATIONS.search(text))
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

    A new line starts at a long pause, at a Whisper segment start, at a capitalised word
    (a new sentence), at a shorter pause or after punctuation once the current line has
    SOFT_MIN_WORDS words, or when the line is too long.
    """
    segment_starts = segment_starts or set()
    lines: list[list[Word]] = []
    for w in words:
        cur = lines[-1] if lines else None
        if cur is None:
            lines.append([w])
            continue
        gap = w.start - cur[-1].end
        text = w.text.strip()
        capital = text[:1].isupper() and not I_WORDS.match(text)
        after_punct = cur[-1].text.strip()[-1:] in ",.!?;:"
        new_line = (
            gap >= LINE_GAP_SEC
            or (w.start in segment_starts and len(cur) >= 2)
            or (capital and len(cur) >= CAPITAL_MIN_WORDS)
            or ((gap >= SOFT_GAP_SEC or after_punct) and len(cur) >= SOFT_MIN_WORDS)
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
        if HALLUCINATIONS.search(text) or SOUND_TAG.match(text) or MUSIC_TAG_LINE.match(text):
            continue
        result.append({"start": _r(line[0].start), "end": _r(line[-1].end), "text": text})
    return result


_MODELS: dict[tuple[str, str], object] = {}
# Set once a GPU run has failed (e.g. a card without the CUDA libraries), so later
# tracks go straight to the CPU instead of failing on the GPU again.
_GPU_FAILED = False
_DLL_DIRS_ADDED = False


def _add_nvidia_dll_dirs() -> None:
    """On Windows, make the CUDA libraries from the `lyrics-gpu` extra findable.

    pip's nvidia-cublas-cu12 / nvidia-cudnn-cu12 put their DLLs in nvidia/<lib>/bin,
    which is not on the DLL search path. No-op elsewhere or without the extra.
    """
    global _DLL_DIRS_ADDED
    if _DLL_DIRS_ADDED or sys.platform != "win32":
        return
    _DLL_DIRS_ADDED = True
    try:
        import nvidia  # namespace package from the nvidia-* wheels
    except ImportError:
        return
    for base in getattr(nvidia, "__path__", []):
        for lib in ("cublas", "cudnn"):
            bin_dir = os.path.join(base, lib, "bin")
            if os.path.isdir(bin_dir):
                os.add_dll_directory(bin_dir)
                os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")


def _gpu_available() -> bool:
    """A CUDA card is visible. This does not prove the CUDA libraries load: that only
    shows when the model runs, so transcribe_words falls back to the CPU on failure."""
    if _GPU_FAILED:
        return False
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def _load_model(name: str, device: str):
    key = (name, device)
    if key not in _MODELS:
        from faster_whisper import WhisperModel

        if device == "cuda":
            _add_nvidia_dll_dirs()
        compute = "float16" if device == "cuda" else "int8"
        _MODELS[key] = WhisperModel(name, device=device, compute_type=compute)
    return _MODELS[key]


def _transcribe_on(
    device: str, audio: np.ndarray, model: str, language: str | None
) -> tuple[list[Word], set[float]]:
    segments, _info = _load_model(model, device).transcribe(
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
    # `segments` is lazy: decoding (and any missing-CUDA-library error) happens in this
    # loop, so it has to stay inside the caller's GPU-to-CPU fallback.
    words: list[Word] = []
    starts: set[float] = set()
    for seg in segments:
        if drop_segment(seg.no_speech_prob, seg.compression_ratio, seg.avg_logprob, seg.text):
            continue
        seg_words = seg.words or []
        if seg_words:
            starts.add(float(seg_words[0].start))
        for w in seg_words:
            words.append(Word(float(w.start), float(w.end), w.word, float(w.probability)))
    return words, starts


def transcribe_words(
    y: np.ndarray, sr: int, model: str = DEFAULT_MODEL, language: str | None = None
) -> tuple[list[Word], set[float]]:
    """Run Whisper with word timestamps. Returns (words, segment start times).

    Uses the GPU when there is one; if the GPU run fails for any reason (most often a
    card without the CUDA libraries), warns and runs again on the CPU.
    """
    global _GPU_FAILED
    audio = y if sr == WHISPER_SR else librosa.resample(y, orig_sr=sr, target_sr=WHISPER_SR)
    audio = np.ascontiguousarray(audio, dtype=np.float32)
    if _gpu_available():
        try:
            return _transcribe_on("cuda", audio, model, language)
        except ImportError:
            raise
        except Exception as exc:
            _GPU_FAILED = True
            _MODELS.pop((model, "cuda"), None)
            print(
                f"lyrics: GPU failed ({type(exc).__name__}: {exc}), using the CPU instead. "
                "For the GPU install the CUDA libraries: uv sync --extra lyrics-gpu",
                file=sys.stderr,
            )
    return _transcribe_on("cpu", audio, model, language)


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
