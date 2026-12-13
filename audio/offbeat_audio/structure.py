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
EDGE_SKIP_SEC = 15.0  # the hook is never picked this close to the start or the end
NOVELTY_HALF = 4  # checkerboard kernel half-size, in bars
MIN_SECTION_BARS = 4
REPEAT_SIM = 0.55  # diagonal similarity above which a window counts as a repeat
SPLIT_BLOCK = 4  # bars compared on each side of a candidate split inside a segment
SPLIT_GAP = 0.25  # within-block minus across-block similarity needed to split
PRE_CHORUS_MAX_BARS = 8
BRIDGE_MATCH = 0.5  # a later verse-like part matching no earlier verse below this is a bridge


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
    c, m, loud = raw_bar_features(y, sr, edges)
    chroma, timbre = center_features(c, m, np.ones(len(c), dtype=bool))
    return chroma, timbre, loud


def center_features(c: np.ndarray, m: np.ndarray, mask: np.ndarray) -> tuple[np.ndarray, ...]:
    """Unit-length chroma and timbre rows, centred (and scaled) over the bars in mask.

    Centring over a subset of bars (e.g. everything but the chorus) makes the
    differences inside that subset stand out instead of being dwarfed by the chorus.
    """
    m = (m - m[mask].mean(axis=0)) / np.maximum(m[mask].std(axis=0), 1e-8)
    return _unit_rows(c - c[mask].mean(axis=0)), _unit_rows(m)


def raw_bar_features(y: np.ndarray, sr: int, edges: np.ndarray) -> tuple[np.ndarray, ...]:
    """Per-bar (chroma scaled to max 1, MFCC 1-13, loudness), not centred."""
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
    return c, per_bar(mfcc[:, :n]), per_bar(rms[:, :n])[:, 0]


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


def split_segments(
    bounds: list[int], n: int, ssm: np.ndarray, chorus_bars: np.ndarray
) -> list[int]:
    """Split long non-chorus segments where their content changes (verse -> pre-chorus).

    ssm should come from features centred over the non-chorus bars. For each candidate
    bar we compare the blocks of SPLIT_BLOCK bars on each side: mean similarity inside
    the two blocks minus the similarity across them. The best local peak above SPLIT_GAP
    becomes a boundary.
    """
    k = SPLIT_BLOCK
    out = list(bounds)
    for a, b in zip(bounds, [*bounds[1:], n], strict=True):
        if b - a < 2 * MIN_SECTION_BARS or chorus_bars[a:b].mean() >= 0.5:
            continue
        gap = np.zeros(n)
        for i in range(a + 1, b):
            left, right = slice(max(a, i - k), i), slice(i, min(b, i + k))
            within = (ssm[left, left].mean() + ssm[right, right].mean()) / 2
            gap[i] = within - ssm[left, right].mean()
        cands = range(a + MIN_SECTION_BARS, b - MIN_SECTION_BARS + 1)
        best = max(cands, key=lambda i: gap[i])
        if gap[best] >= SPLIT_GAP and gap[best] >= gap[max(a, best - 2) : min(b, best + 3)].max():
            out.append(best)
    return sorted(set(out))


def sequence_match(chroma: np.ndarray, s1: tuple[int, int], s2: tuple[int, int]) -> float:
    """How well s1 repeats s2 bar by bar: best mean chroma similarity over small shifts.

    A second verse replays the first verse's chord sequence; a bridge does not, even
    when it uses the same chords and instruments.
    """
    best = -1.0
    for shift in range(-2, 3):
        off = s2[0] - s1[0] + shift  # bar t of s1 is compared with bar t + off of s2
        lo = max(s1[0], s2[0] - off)
        hi = min(s1[1], s2[1] - off)
        if hi - lo < min(MIN_SECTION_BARS, s1[1] - s1[0], s2[1] - s2[0]):
            continue
        idx = np.arange(lo, hi)
        best = max(best, float((chroma[idx] * chroma[idx + off]).sum(axis=1).mean()))
    return best


def inside_edges(edges: np.ndarray, length: int) -> np.ndarray:
    """Per window start bar: True when the window keeps EDGE_SKIP_SEC from both ends."""
    starts = edges[: len(edges) - length]
    ends = edges[length:]
    return (starts >= edges[0] + EDGE_SKIP_SEC) & (ends <= edges[-1] - EDGE_SKIP_SEC)


def find_hook(
    chroma: np.ndarray,
    timbre: np.ndarray,
    loud: np.ndarray,
    bar_sec: float,
    edges: np.ndarray | None = None,
) -> tuple[int, int, float, list[int]]:
    """Return (start bar, length in bars, confidence, start bars of all occurrences).

    With the bar `edges`, the hook is never picked in the first or last EDGE_SKIP_SEC
    (a repeating intro or outro is not the hook); a track with no window left is
    searched whole. Its repeats are still listed anywhere: a song can end on a chorus.
    """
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
    allowed = np.ones(m, dtype=bool)
    if edges is not None:
        inner = inside_edges(np.asarray(edges, dtype=float), length)[:m]
        if inner.any():
            allowed[: len(inner)] = inner
            allowed[len(inner) :] = False
    start = int(np.argmax(np.where(allowed, score, -np.inf)))

    occ = [start]
    for j in np.argsort(-d[start]):
        if d[start, j] < REPEAT_SIM:
            break
        if all(abs(int(j) - o) >= length for o in occ):
            occ.append(int(j))
    confidence = float(np.clip(rep[start], 0, 1)) * min(1.0, 0.5 + 0.25 * (len(occ) - 1))
    return start, length, confidence, sorted(occ)


def label_sections(
    bounds: list[int],
    n: int,
    hook_occ: list[int],
    hook_len: int,
    loud: np.ndarray,
    sim,
    match,
) -> list[str]:
    """Label segments. sim(s1, s2) compares average sound, match(s1, s2) bar-by-bar
    chord sequence (see sequence_match)."""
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
        # Pre-chorus: a short part between a verse and the chorus that is not just
        # more of that verse.
        if (
            nxt == "chorus"
            and prev == "verse"
            and (b - a) <= PRE_CHORUS_MAX_BARS
            and match(segs[i], segs[i - 1]) < BRIDGE_MATCH
        ):
            labels[i] = "pre_chorus"
            continue
        # Bridge: after the first chorus, a part that replays no earlier verse.
        if first_chorus is not None and i > first_chorus:
            earlier = [j for j in verse_ids if j < i and labels[j] == "verse"]
            if earlier and (
                max(sim(segs[i], segs[j]) for j in earlier) < 0.3
                or max(match(segs[i], segs[j]) for j in earlier) < BRIDGE_MATCH
            ):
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

    raw_c, raw_m, loud = raw_bar_features(y, sr, edges)
    chroma, timbre = center_features(raw_c, raw_m, np.ones(n, dtype=bool))
    bar_sec = float(np.median(np.diff(edges)))

    start, length, confidence, occ = find_hook(chroma, timbre, loud, bar_sec, edges)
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

    # Second pass without the chorus: verse vs pre-chorus vs bridge differences are
    # small next to the chorus, so look at them with features centred on the rest.
    chorus_bars = np.zeros(n, dtype=bool)
    for o in occ:
        chorus_bars[o : o + length] = True
    local_c, local_m = chroma, timbre
    if (~chorus_bars).sum() >= 2 * MIN_SECTION_BARS:
        local_c, local_m = center_features(raw_c, raw_m, ~chorus_bars)
        local_ssm = 0.5 * (local_c @ local_c.T) + 0.5 * (local_m @ local_m.T)
        bounds = split_segments(bounds, n, local_ssm, chorus_bars)

    def seq_match(s1: tuple[int, int], s2: tuple[int, int]) -> float:
        return sequence_match(local_c, s1, s2)

    feats = np.hstack([chroma, timbre])  # harmony and instrumentation, equal weight

    def seg_sim(s1: tuple[int, int], s2: tuple[int, int]) -> float:
        a = _unit_rows(feats[s1[0] : s1[1]].mean(axis=0, keepdims=True))
        b = _unit_rows(feats[s2[0] : s2[1]].mean(axis=0, keepdims=True))
        return float((a @ b.T)[0, 0])

    labels = label_sections(bounds, n, occ, length, loud, seg_sim, seq_match)

    sections: list[dict] = []
    for (a, b), lab in zip(zip(bounds, [*bounds[1:], n], strict=True), labels, strict=True):
        if sections and sections[-1]["label"] == lab:
            sections[-1]["end"] = _r(edges[b])
        else:
            sections.append({"label": lab, "start": _r(edges[a]), "end": _r(edges[b])})
    sections[0]["start"] = 0.0
    sections[-1]["end"] = _r(duration)
    return sections, hook
