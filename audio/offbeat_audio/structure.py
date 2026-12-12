"""Section and hook (chorus) detection on a bar grid.

Everything is computed per bar (between consecutive downbeats), so every boundary we
return is a downbeat and the render side can cut on it directly.

- Sections: Foote novelty on a bar self-similarity matrix (harmony + timbre) gives the
  boundaries; segments are then labelled from the hook occurrences and their position.
- Hook: the window of HOOK_BARS bars that repeats best elsewhere in the track (diagonal
  stripes in the chroma self-similarity matrix), weighted by loudness, since the chorus
  is usually the loudest repeated part.
"""

from __future__ import annotations

import librosa
import numpy as np

HOP = 512
MIN_BARS = 8  # below this there is no structure worth finding
HOOK_BARS = 8
HOOK_MAX_SEC = 20.0  # render clips are 7-20 s
NOVELTY_HALF = 4  # checkerboard kernel half-size, in bars
MIN_SECTION_BARS = 4
REPEAT_SIM = 0.55  # diagonal similarity above which a window counts as a repeat


def _r(x: float) -> float:
    return round(float(x), 3)


def _unit_rows(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=1, keepdims=True)
    return m / np.maximum(n, 1e-8)


def _norm01(v: np.ndarray) -> np.ndarray:
    span = v.max() - v.min()
    return (v - v.min()) / span if span > 0 else np.zeros_like(v)


def bar_grid(downbeats: np.ndarray, duration: float) -> np.ndarray:
    """Bar edges in seconds: the downbeats, closed with the track end."""
    edges = [float(t) for t in downbeats if t < duration]
    if not edges:
        return np.array([0.0, duration])
    if duration - edges[-1] > 0.05:
        edges.append(duration)
    return np.array(edges)


def bar_features(y: np.ndarray, sr: int, edges: np.ndarray) -> tuple[np.ndarray, ...]:
    """Per-bar (chroma, timbre, loudness), features centred over the track."""
    frames = librosa.time_to_frames(edges, sr=sr, hop_length=HOP)
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=HOP)
    mfcc = librosa.feature.mfcc(y=y, sr=sr, hop_length=HOP, n_mfcc=14)[1:]
    rms = librosa.feature.rms(y=y, hop_length=HOP)
    n = min(chroma.shape[1], mfcc.shape[1], rms.shape[1])
    frames = np.clip(frames, 0, n)

    def per_bar(feat: np.ndarray) -> np.ndarray:
        cols = []
        for a, b in zip(frames[:-1], frames[1:], strict=True):
            seg = feat[:, a:b] if b > a else feat[:, min(a, n - 1) : min(a, n - 1) + 1]
            cols.append(seg.mean(axis=1))
        return np.array(cols)

    c = per_bar(chroma[:, :n])
    c = c / np.maximum(c.max(axis=1, keepdims=True), 1e-8)
    m = per_bar(mfcc[:, :n])
    m = (m - m.mean(axis=0)) / np.maximum(m.std(axis=0), 1e-8)
    loud = per_bar(rms[:, :n])[:, 0]
    return _unit_rows(c - c.mean(axis=0)), _unit_rows(m), loud


def novelty_boundaries(ssm: np.ndarray) -> list[int]:
    """Bar indices where a new section starts (always includes 0)."""
    n = len(ssm)
    k = NOVELTY_HALF
    sign = np.r_[-np.ones(k), np.ones(k)]
    kernel = np.outer(sign, sign)  # +1 within-block, -1 across
    padded = np.pad(ssm, k, mode="edge")
    nov = np.array([(padded[i : i + 2 * k, i : i + 2 * k] * kernel).sum() for i in range(n)])
    nov = np.maximum(nov, 0)
    if nov.max() <= 0:
        return [0]
    # Local maxima (within +-2 bars) that reach a fraction of the strongest change.
    thresh = 0.3 * nov.max()
    bounds = [0]
    for i in np.argsort(-nov):
        if nov[i] < thresh:
            break
        if i < MIN_SECTION_BARS or n - i < MIN_SECTION_BARS:
            continue
        if nov[i] < nov[max(0, i - 2) : i + 3].max():
            continue
        if all(abs(i - b) >= MIN_SECTION_BARS for b in bounds):
            bounds.append(int(i))
    return sorted(bounds)


def diag_similarity(ssm: np.ndarray, length: int) -> np.ndarray:
    """D[i, j] = mean similarity of bars i..i+L-1 against j..j+L-1 (aligned)."""
    n = len(ssm) - length + 1
    d = np.zeros((n, n))
    for o in range(length):
        d += ssm[o : o + n, o : o + n]
    return d / length


def find_hook(
    chroma: np.ndarray, timbre: np.ndarray, loud: np.ndarray, bar_sec: float
) -> tuple[int, int, float, list[int]]:
    """Return (start bar, length in bars, confidence, start bars of all occurrences)."""
    n = len(chroma)
    length = HOOK_BARS
    while length > 4 and length * bar_sec > HOOK_MAX_SEC:
        length //= 2
    length = min(length, max(2, n // 2))

    ssm = 0.7 * (chroma @ chroma.T) + 0.3 * (timbre @ timbre.T)
    d = diag_similarity(ssm, length)
    m = len(d)
    idx = np.arange(m)
    overlap = np.abs(idx[:, None] - idx[None, :]) < length
    d_off = np.where(overlap, -np.inf, d)
    rep = d_off.max(axis=1)
    rep = np.where(np.isfinite(rep), rep, 0.0)
    repeats = (d_off > REPEAT_SIM).sum(axis=1)

    win_loud = np.convolve(loud, np.ones(length) / length, mode="valid")[:m]
    score = np.clip(rep, 0, 1) + 0.6 * _norm01(win_loud) + 0.1 * np.minimum(repeats, 3)
    start = int(np.argmax(score))

    occ = [start]
    for j in np.argsort(-d[start]):
        if d[start, j] < REPEAT_SIM:
            break
        if all(abs(int(j) - o) >= length for o in occ):
            occ.append(int(j))
    confidence = float(np.clip(rep[start], 0, 1)) * min(1.0, 0.5 + 0.25 * (len(occ) - 1))
    return start, length, confidence, sorted(occ)


def label_sections(
    bounds: list[int], n: int, hook_occ: list[int], hook_len: int, loud: np.ndarray, sim
) -> list[str]:
    segs = list(zip(bounds, [*bounds[1:], n], strict=True))
    chorus_bars = np.zeros(n, dtype=bool)
    for o in hook_occ:
        chorus_bars[o : o + hook_len] = True
    med_loud = np.median(loud)

    labels = []
    for a, b in segs:
        labels.append("chorus" if chorus_bars[a:b].mean() >= 0.5 else "verse")

    first_chorus = next((i for i, lab in enumerate(labels) if lab == "chorus"), None)
    last_chorus = max((i for i, lab in enumerate(labels) if lab == "chorus"), default=None)

    a, b = segs[-1]
    if (
        labels[-1] != "chorus"
        and len(segs) > 2
        and (loud[a:b].mean() < 0.8 * med_loud or (b - a) <= MIN_SECTION_BARS)
        and last_chorus is not None
    ):
        labels[-1] = "outro"
    # Intro: the opening part, if it is quiet and does not come back later as a verse.
    # Checked after the outro, which often sounds like the intro.
    a, b = segs[0]
    if labels[0] != "chorus" and len(segs) > 1 and loud[a:b].mean() < 0.8 * med_loud:
        later = [sim(segs[0], segs[j]) for j in range(1, len(segs)) if labels[j] == "verse"]
        if not later or max(later) < 0.6:
            labels[0] = "intro"

    verse_ids = [i for i, lab in enumerate(labels) if lab == "verse"]
    for i in verse_ids:
        a, b = segs[i]
        nxt = labels[i + 1] if i + 1 < len(labels) else None
        prev = labels[i - 1] if i > 0 else None
        if nxt == "chorus" and prev == "verse" and (b - a) <= MIN_SECTION_BARS + 2:
            labels[i] = "pre_chorus"
            continue
        if first_chorus is not None and i > first_chorus:
            others = [
                sim(segs[i], segs[j])
                for j in verse_ids
                if j != i and labels[j] == "verse" and j < i
            ]
            if others and max(others) < 0.3:
                labels[i] = "bridge"
    return labels


def detect_structure(
    y: np.ndarray, sr: int, downbeats: np.ndarray, duration: float
) -> tuple[list[dict], dict] | None:
    """Return (sections, hook) on the downbeat grid, or None if the track is too short."""
    edges = bar_grid(np.asarray(downbeats), duration)
    n = len(edges) - 1
    if n < MIN_BARS or float(np.abs(y).max(initial=0.0)) < 1e-4:
        return None

    chroma, timbre, loud = bar_features(y, sr, edges)
    bar_sec = float(np.median(np.diff(edges)))

    start, length, confidence, occ = find_hook(chroma, timbre, loud, bar_sec)
    hook = {
        "start": _r(edges[start]),
        "end": _r(edges[min(start + length, n)]),
        "confidence": round(confidence, 2),
    }

    ssm = 0.5 * (chroma @ chroma.T) + 0.5 * (timbre @ timbre.T)
    bounds = novelty_boundaries(ssm)
    # Chorus starts are strong boundaries even when novelty misses them.
    for o in occ:
        if all(abs(o - b) >= MIN_SECTION_BARS // 2 for b in bounds) and 0 < o < n:
            bounds.append(o)
        end = o + length
        if all(abs(end - b) >= MIN_SECTION_BARS // 2 for b in bounds) and 0 < end < n:
            bounds.append(end)
    bounds = sorted(set(bounds))

    feats = np.hstack([chroma, timbre])  # harmony and instrumentation, equal weight

    def seg_sim(s1: tuple[int, int], s2: tuple[int, int]) -> float:
        a = _unit_rows(feats[s1[0] : s1[1]].mean(axis=0, keepdims=True))
        b = _unit_rows(feats[s2[0] : s2[1]].mean(axis=0, keepdims=True))
        return float((a @ b.T)[0, 0])

    labels = label_sections(bounds, n, occ, length, loud, seg_sim)

    sections: list[dict] = []
    for (a, b), lab in zip(zip(bounds, [*bounds[1:], n], strict=True), labels, strict=True):
        if sections and sections[-1]["label"] == lab:
            sections[-1]["end"] = _r(edges[b])
        else:
            sections.append({"label": lab, "start": _r(edges[a]), "end": _r(edges[b])})
    sections[0]["start"] = 0.0
    sections[-1]["end"] = _r(duration)
    return sections, hook
