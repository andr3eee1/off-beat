"""Where a video sits in the song, found from the video's own sound.

A cut from the official music video carries the track as its sound. Both are
decoded to mono 8 kHz, turned into log energies in a few frequency bands every
10 ms, and the clip is slid along the track: at each position the bands are
compared with a normalised correlation (1.0 = the same sound, louder or quieter).
The best position counts only if it scores well and clearly beats the positions
around it (see `match`), so a phone video with crowd noise, another song or no
sound at all gets no position and is used freely.

`locate` returns the song time at which second 0 of the video plays.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from offbeat_render.ffmpeg import ffmpeg_exe

SR = 8000
HOP = 80  # 10 ms
WIN = 512
BANDS = 32
MIN_SOUND_SEC = 2.0
MAX_CLIP_SEC = 30.0  # enough sound to place a clip; longer only costs time
MIN_SCORE = 0.6
MIN_PEAK = 0.15
GAP_SEC = 0.1  # positions this close to the best are the same match
NEAR_SEC = 2.0


def decode(path: Path, max_sec: float | None = None) -> np.ndarray | None:
    """Mono SR samples of the file's sound, or None if it has none."""
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostdin"]
    if max_sec:
        cmd += ["-t", str(max_sec)]
    cmd += ["-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "pipe:1"]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        return None
    x = np.frombuffer(proc.stdout, dtype=np.float32)
    return x if len(x) >= MIN_SOUND_SEC * SR else None


def features(x: np.ndarray) -> np.ndarray:
    """(frames, BANDS) log band energies relative to the frame's mean, every HOP samples."""
    if len(x) < WIN:
        return np.zeros((0, BANDS))
    frames = np.lib.stride_tricks.sliding_window_view(x, WIN)[::HOP] * np.hanning(WIN)
    power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    # log-spaced bands from ~60 Hz to 4 kHz
    edges = np.unique(np.geomspace(4, WIN // 2 + 1, BANDS + 1).astype(int))
    bands = np.add.reduceat(power, edges[:-1], axis=1)[:, : len(edges) - 1]
    if bands.shape[1] < BANDS:
        bands = np.pad(bands, ((0, 0), (0, BANDS - bands.shape[1])))
    # a floor well under the loud parts, so near-silent bands do not swing wildly
    # with any hiss on top; then subtract each frame's mean, so the loudness
    # envelope (the beat, which any song at that tempo shares) drops out and the
    # spectral shape (notes, voice) is what gets compared
    logs = np.log(bands + 1e-3 * bands.mean() + 1e-12)
    return logs - logs.mean(axis=1, keepdims=True)


def scores(track: np.ndarray, clip: np.ndarray) -> np.ndarray:
    """Normalised correlation of `clip` against `track` at every lag (in frames)."""
    t, n = len(track), len(clip)
    if n == 0 or n > t:
        return np.zeros(0)
    c = clip - clip.mean(axis=0)
    c_std = c.std(axis=0)
    live = c_std > 1e-3  # bands that are silent in the clip say nothing
    if not live.any():
        return np.zeros(t - n + 1)
    c = c[:, live] / c_std[live]
    s = track[:, live]
    size = 1 << (t + n).bit_length()
    num = np.fft.irfft(
        np.fft.rfft(s, size, axis=0) * np.conj(np.fft.rfft(c, size, axis=0)), size, axis=0
    )
    num = num[: t - n + 1]
    # standard deviation of every track window of n frames, from running sums
    c1 = np.vstack([np.zeros((1, s.shape[1])), np.cumsum(s, axis=0)])
    c2 = np.vstack([np.zeros((1, s.shape[1])), np.cumsum(s * s, axis=0)])
    mean = (c1[n:] - c1[:-n]) / n
    var = (c2[n:] - c2[:-n]) / n - mean * mean
    std = np.sqrt(np.maximum(var, 0.0))
    per_band = np.where(std > 1e-3, num / (n * np.maximum(std, 1e-3)), 0.0)
    return per_band.mean(axis=1)


def match(track: np.ndarray, clip: np.ndarray) -> tuple[float, float] | None:
    """(song time of clip second 0, score) of the best position, or None if unsure.

    The best position must score MIN_SCORE and stand out from the positions
    around it (up to NEAR_SEC away) by MIN_PEAK. Another song at the same tempo
    lines up on every beat and scores alike everywhere nearby; the real source
    only lines up at one moment. A repeated chorus far away does not count
    against the match: either place has the same sound.
    """
    sc = scores(track, clip)
    if not len(sc):
        return None
    lag = int(np.argmax(sc))
    fps = SR / HOP
    gap, near = int(GAP_SEC * fps), int(NEAR_SEC * fps)
    around = np.concatenate(
        [sc[max(0, lag - near) : max(0, lag - gap)], sc[lag + gap + 1 : lag + near + 1]]
    )
    rest = float(around.max()) if len(around) else -1.0
    best = float(sc[lag])
    if best < MIN_SCORE or best - rest < MIN_PEAK:
        return None
    return lag / fps, best


class Locator:
    """Places videos in one track; the track is decoded once."""

    def __init__(self, audio: Path):
        x = decode(Path(audio))
        self.track = features(x) if x is not None else np.zeros((0, BANDS))

    def locate(self, video: Path) -> float | None:
        """Song time at which second 0 of `video` plays, or None if its sound is not the track."""
        if not len(self.track):
            return None
        x = decode(Path(video), MAX_CLIP_SEC)
        if x is None:
            return None
        found = match(self.track, features(x))
        return None if found is None else round(found[0], 3)
