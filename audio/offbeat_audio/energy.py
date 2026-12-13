"""Energy/mood per second and drop detection.

- Energy: loudness per second in dB, mapped to 0-1 half on a fixed scale (so a quiet
  ambient track never reads as "explosive") and half relative to the loudest part of
  the track (so the quiet and loud parts of one song still differ).
- Mood: a label from the energy band.
- Drops: downbeats where the bass and overall loudness jump up from the previous bars
  into one of the loudest parts of the track (the moment the kick and bass come back
  after a build-up or breakdown). Each one is then moved to the beat where the music
  really comes back in: around a break the beat tracker's bar line can sit a beat away
  from it. Usually that is the downbeat itself, and nothing moves.
"""

from __future__ import annotations

import librosa
import numpy as np

from offbeat_audio.structure import bar_grid

HOP = 512
EPS = 1e-10

# Energy scale.
ABS_FLOOR_DB = -40.0  # dBFS RMS that maps to 0 on the fixed scale
ABS_CEIL_DB = -8.0  # loud mastered EDM sits around -8 dBFS RMS
REL_RANGE_DB = 24.0  # this far below the track's loud level maps to 0
MOODS = [(0.3, "chill"), (0.55, "groove"), (0.8, "hype"), (1.01, "explosive")]

# Drops.
BASS_HZ = 150.0
DROP_CONTEXT_BARS = 2  # bars compared before and after a candidate downbeat
DROP_MIN_BASS_JUMP_DB = 6.0
DROP_MIN_FULL_JUMP_DB = 3.0
DROP_LOUD_MARGIN_DB = 1.5  # after the drop: within this of the 75th percentile bar
DROP_MIN_GAP_BARS = 8
DROP_SEARCH_BEATS = 1.25  # how far from the bar line the real hit is looked for
DROP_RISE_SEC = 0.2  # loudness compared over this long just before and just after
DROP_MIN_HIT_RISE_DB = 6.0  # a smaller jump is no clear hit: keep the bar line


def _r(x: float) -> float:
    return round(float(x), 3)


def _db(p: np.ndarray) -> np.ndarray:
    return 10.0 * np.log10(np.maximum(p, EPS))


def mood_for(energy: float) -> str:
    return next(label for top, label in MOODS if energy < top)


def energy_per_sec(y: np.ndarray, sr: int) -> list[dict]:
    """One entry per started second of audio: {sec, energy 0-1, mood}."""
    n_sec = int(np.ceil(len(y) / sr))
    if n_sec == 0:
        return []
    power = np.array([np.mean(y[s * sr : (s + 1) * sr] ** 2) for s in range(n_sec)])
    db = _db(power)
    absolute = np.clip((db - ABS_FLOOR_DB) / (ABS_CEIL_DB - ABS_FLOOR_DB), 0, 1)
    if power.max() > EPS:
        loud_ref = float(np.percentile(db[power > EPS], 95))
        relative = np.clip((db - (loud_ref - REL_RANGE_DB)) / REL_RANGE_DB, 0, 1)
    else:
        relative = np.zeros(n_sec)
    energy = 0.5 * absolute + 0.5 * relative
    return [
        {"sec": s, "energy": round(float(e), 2), "mood": mood_for(float(e))}
        for s, e in enumerate(energy)
    ]


def _bar_levels(y: np.ndarray, sr: int, edges: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per-bar (full-band dB, bass dB) from the mean power of each bar."""
    spec = np.abs(librosa.stft(y, hop_length=HOP)) ** 2
    freqs = librosa.fft_frequencies(sr=sr)
    full = spec.sum(axis=0)
    bass = spec[freqs <= BASS_HZ].sum(axis=0)
    frames = np.clip(librosa.time_to_frames(edges, sr=sr, hop_length=HOP), 0, len(full))
    full_bars, bass_bars = [], []
    for a, b in zip(frames[:-1], frames[1:], strict=True):
        b = max(b, a + 1)
        full_bars.append(full[a:b].mean() if a < len(full) else 0.0)
        bass_bars.append(bass[a:b].mean() if a < len(bass) else 0.0)
    return _db(np.array(full_bars)), _db(np.array(bass_bars))


def _loudness(y: np.ndarray, sr: int) -> tuple[np.ndarray, float]:
    """Loudness in dB every HOP samples, and the time between two values."""
    rms = librosa.feature.rms(y=y, frame_length=2 * HOP, hop_length=HOP)[0]
    return _db(rms**2), HOP / sr


def _hit_near(at: float, loud: np.ndarray, step: float, beats: np.ndarray) -> float:
    """The beat nearest to where the music jumps up most, within about a beat of `at`.

    `at` is a bar line. When the jump is weak, or the nearest beat is `at` itself, `at`
    is kept, so drops on a correct bar line never move."""
    if len(beats) < 2:
        return at
    beat = float(np.median(np.diff(beats)))
    w = max(1, round(DROP_RISE_SEC / step))
    lo = max(w, int((at - DROP_SEARCH_BEATS * beat) / step))
    hi = min(len(loud) - w, int((at + DROP_SEARCH_BEATS * beat) / step) + 1)
    if hi <= lo:
        return at
    rise = np.array([loud[k : k + w].mean() - loud[k - w : k].mean() for k in range(lo, hi)])
    best = int(np.argmax(rise))
    if rise[best] < DROP_MIN_HIT_RISE_DB:
        return at
    hit = (lo + best) * step
    near = [float(b) for b in beats if abs(b - hit) <= beat / 2]
    nearest = min([at, *near], key=lambda b: abs(b - hit))
    return nearest


def detect_drops(
    y: np.ndarray,
    sr: int,
    downbeats: np.ndarray,
    duration: float,
    beats: np.ndarray | None = None,
) -> list[float]:
    """Drop times in seconds: on the downbeat, or with `beats`, on the beat of the hit."""
    edges = bar_grid(np.asarray(downbeats), duration)
    n = len(edges) - 1
    k = DROP_CONTEXT_BARS
    if n < 2 * k + 1 or float(np.abs(y).max(initial=0.0)) < 1e-4:
        return []

    full, bass = _bar_levels(y, sr, edges)
    loud_level = float(np.percentile(full, 75))

    candidates = []
    for i in range(k, n - k + 1):
        bass_jump = bass[i : i + k].mean() - bass[i - k : i].mean()
        full_jump = full[i : i + k].mean() - full[i - k : i].mean()
        after = full[i : i + k].mean()
        if (
            bass_jump >= DROP_MIN_BASS_JUMP_DB
            and full_jump >= DROP_MIN_FULL_JUMP_DB
            and after >= loud_level - DROP_LOUD_MARGIN_DB
        ):
            candidates.append((bass_jump + full_jump, i))

    picked: list[int] = []
    for _, i in sorted(candidates, reverse=True):
        if all(abs(i - j) >= DROP_MIN_GAP_BARS for j in picked):
            picked.append(i)
    times = [float(edges[i]) for i in sorted(picked)]
    if beats is not None and len(beats):
        loud, step = _loudness(y, sr)
        times = [_hit_near(t, loud, step, np.asarray(beats, dtype=float)) for t in times]
    return [_r(t) for t in times]
