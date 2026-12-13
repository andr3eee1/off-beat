"""Beat, downbeat and tempo analysis with librosa."""

from __future__ import annotations

from pathlib import Path

import librosa
import numpy as np

from offbeat_audio.energy import detect_drops, energy_per_sec
from offbeat_audio.lyrics import DEFAULT_MODEL, extract_lyrics
from offbeat_audio.structure import detect_structure

SR = 22050
HOP = 512
BEATS_PER_BAR = 4
HOOK_PLACEHOLDER_BARS = 8


def _r(x: float) -> float:
    return round(float(x), 3)


def load(path: str | Path) -> tuple[np.ndarray, int]:
    y, sr = librosa.load(str(path), sr=SR, mono=True)
    return y, sr


def track_beats(y: np.ndarray, sr: int) -> tuple[float, np.ndarray]:
    """Return (bpm, beat times in seconds)."""
    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=HOP)
    tempo, beat_frames = librosa.beat.beat_track(
        onset_envelope=onset_env, sr=sr, hop_length=HOP, units="frames", trim=False
    )
    # trim=False: the default trim drops "weak" beats at both ends relative to the
    # loudest part, which cuts whole quiet intros/verses out of the grid.
    beat_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=HOP)
    return bpm_from_beats(beat_times, float(np.atleast_1d(tempo)[0])), beat_times


# Fewer beats than this and the grid says little about the tempo; keep librosa's estimate.
MIN_BEATS_FOR_BPM = 8


def bpm_from_beats(beat_times: np.ndarray, fallback: float) -> float:
    """Tempo implied by the beat grid: the slope of beat time against beat number.

    librosa's own tempo estimate is quantized to whole autocorrelation lags, which around
    120-140 BPM only allows ..., 117.45, 123.05, 129.2, 136.0 (a 121 BPM track reports
    123.05). The beats themselves are tracked finely, so a line fitted through all of them
    gives the real tempo, and averages out the frame rounding of each single beat (#103).
    """
    beats = np.asarray(beat_times, dtype=float)
    if len(beats) < MIN_BEATS_FOR_BPM:
        return fallback
    seconds_per_beat = np.polyfit(np.arange(len(beats)), beats, 1)[0]
    if seconds_per_beat <= 0:
        return fallback
    return 60.0 / seconds_per_beat


def pick_downbeats(y: np.ndarray, sr: int, beat_times: np.ndarray) -> np.ndarray:
    """Choose which beat in each bar is the downbeat, assuming 4/4.

    Downbeats usually carry the kick and harmonic changes, so for each of the four
    possible bar phases we score the low-frequency onset strength plus chroma change
    at those beats, and keep the strongest phase.
    """
    if len(beat_times) < BEATS_PER_BAR:
        return beat_times.copy()

    mel = librosa.feature.melspectrogram(y=y, sr=sr, hop_length=HOP, n_mels=64, fmax=8000)
    # Bottom 8 bands (roughly < 300 Hz: kick and bass). Log1p compression rather than dB:
    # in dB the faint low-frequency leakage of a hi-hat or click rising from the noise
    # floor looks as big as a kick, which picks the wrong bar phase.
    low_pow = mel[:8].sum(axis=0)
    peak = low_pow.max()
    low = np.log1p(100.0 * low_pow / peak) if peak > 0 else np.zeros_like(low_pow)
    low_onset = np.maximum(0.0, np.diff(low, prepend=low[:1]))

    chroma = librosa.feature.chroma_stft(y=y, sr=sr, hop_length=HOP)
    beat_frames = librosa.time_to_frames(beat_times, sr=sr, hop_length=HOP)
    beat_frames = np.clip(beat_frames, 0, chroma.shape[1] - 1)
    # sync pads a segment before the first beat, so column j covers the frames up to
    # beat j and column j + 1 the frames after it: diff[j] is the change at beat j.
    beat_chroma = librosa.util.sync(chroma, beat_frames, aggregate=np.median)
    chroma_change = np.linalg.norm(np.diff(beat_chroma, axis=1), axis=0)
    chroma_change = np.pad(chroma_change, (0, max(0, len(beat_frames) - len(chroma_change))))
    chroma_change = chroma_change[: len(beat_frames)]

    # Strongest low onset in a small window around each beat absorbs tracker jitter.
    win = 2
    low_at_beat = np.array(
        [low_onset[max(0, f - win) : f + win + 1].max() for f in beat_frames], dtype=float
    )

    def norm(v: np.ndarray) -> np.ndarray:
        span = v.max() - v.min()
        return (v - v.min()) / span if span > 0 else np.zeros_like(v)

    score = norm(low_at_beat) + 0.5 * norm(chroma_change)
    phase_scores = [score[p::BEATS_PER_BAR].mean() for p in range(BEATS_PER_BAR)]
    phase = int(np.argmax(phase_scores))
    return beat_times[phase::BEATS_PER_BAR]


def placeholder_hook(downbeats: np.ndarray, duration: float) -> dict:
    """Bar-aligned hook guess for tracks too short or flat to find structure. Confidence 0."""
    if len(downbeats) == 0:
        return {"start": 0.0, "end": _r(min(duration, 15.0)), "confidence": 0.0}
    i = int(np.searchsorted(downbeats, duration / 3))
    i = min(i, max(0, len(downbeats) - 1))
    start = downbeats[i]
    j = i + HOOK_PLACEHOLDER_BARS
    end = downbeats[j] if j < len(downbeats) else duration
    return {"start": _r(start), "end": _r(end), "confidence": 0.0}


def analyze(
    y: np.ndarray, sr: int, lyrics_model: str | None = None, language: str | None = None
) -> dict:
    """Full analysis. Lyrics run only when a faster-whisper model name is given."""
    duration = len(y) / sr
    bpm, beat_times = track_beats(y, sr)
    downbeats = pick_downbeats(y, sr, beat_times)
    structure = detect_structure(y, sr, downbeats, duration)
    sections, hook = structure or ([], placeholder_hook(downbeats, duration))
    return {
        "duration_sec": _r(duration),
        "bpm": round(bpm, 2),
        "beats": [_r(t) for t in beat_times],
        "downbeats": [_r(t) for t in downbeats],
        "sections": sections,
        "hook": hook,
        "drops": detect_drops(y, sr, downbeats, duration, beat_times),
        "lyrics": extract_lyrics(y, sr, lyrics_model, language) if lyrics_model else [],
        "energy_per_sec": energy_per_sec(y, sr),
    }


def analyze_file(
    path: str | Path, lyrics_model: str | None = DEFAULT_MODEL, language: str | None = None
) -> dict:
    y, sr = load(path)
    return analyze(y, sr, lyrics_model=lyrics_model, language=language)


def click_mix(y: np.ndarray, sr: int, beats: list[float], downbeats: list[float]) -> np.ndarray:
    """Track mixed with clicks (high click on downbeats) for checking alignment by ear."""
    n = len(y)
    clicks = librosa.clicks(times=beats, sr=sr, click_freq=1000, length=n)
    accents = librosa.clicks(times=downbeats, sr=sr, click_freq=2000, length=n)
    out = 0.6 * y + 0.4 * clicks + 0.5 * accents
    peak = np.abs(out).max()
    return out / peak if peak > 1 else out
