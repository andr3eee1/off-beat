"""Ad segments for SyncScout: the best 30/15/6 s piece of a track for a brand spot.

For each length, every span from one downbeat to a later downbeat is a candidate, so
the segment always starts and ends on a downbeat. A candidate's length must fit the
ad slot:

- at most END_OVER_SEC (0.25 s) longer than the nominal length, because an ad slot
  cannot run over;
- at most one bar shorter, so a cut on a downbeat is always possible.

When the track has a hook or a drop, only candidates that hold the start of the hook
or a drop are kept. Among those, the score prefers covering more of the hook, a drop
with some build-up before it, high energy, whole 4-bar phrases, starting on a section
boundary, not ending in the middle of a sung line, and a length close to nominal.

A track too short for a length gets its longest downbeat-to-downbeat span with
`"short": true`. A track with fewer than two downbeats, or a length shorter than one
bar, gets no segment for that length.

    python -m offbeat_audio.adsegments analysis.json
    python -m offbeat_audio.adsegments analysis.json --lengths 30 15

Output: {"30": {start, end, duration_sec, bars, contains, short}, "15": ..., "6": ...},
the shape render's `adcuts` reads (it uses start and end).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable
from pathlib import Path

LENGTHS = (30, 15, 6)
END_OVER_SEC = 0.25
# A drop needs this much music before it to land, and this much after it to be heard.
DROP_LEAD_SEC = 0.5
DROP_TAIL_SEC = 1.0
# A segment that ends this far inside a sung line cuts a word.
LYRIC_EDGE_SEC = 0.2
BOUNDARY_SEC = 0.15

W_HOOK = 2.0
W_DROP = 1.5
W_ENERGY = 1.0
W_PHRASE = 0.5
W_BOUNDARY = 0.5
W_MID_LYRIC = 1.0
W_LENGTH = 3.0


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


class _Track:
    def __init__(self, analysis: dict):
        self.downbeats = sorted(float(t) for t in analysis.get("downbeats", []))
        last = self.downbeats[-1] if self.downbeats else 0.0
        self.duration = float(analysis.get("duration_sec", last))
        hook = analysis.get("hook") or {}
        h0, h1 = float(hook.get("start", 0)), float(hook.get("end", 0))
        self.hook = (h0, h1) if h1 > h0 else None
        self.hook_conf = float(hook.get("confidence", 1.0)) if self.hook else 0.0
        self.drops = sorted(float(t) for t in analysis.get("drops", []))
        self.boundaries = sorted(
            {float(s["start"]) for s in analysis.get("sections", [])}
            | ({self.hook[0]} if self.hook else set())
        )
        self.lyrics = [
            (float(x["start"]), float(x["end"]))
            for x in analysis.get("lyrics", [])
            if x.get("text", "").strip()
        ]
        n = int(self.duration) + 1
        self.energy = [0.0] * n
        for e in analysis.get("energy_per_sec", []):
            sec = int(e["sec"])
            if 0 <= sec < n:
                self.energy[sec] = float(e["energy"])

    def bar(self, j: int) -> float:
        """Length of the bar that ends on downbeat j (the one before it if j is 0)."""
        db = self.downbeats
        k = max(j, 1)
        return db[k] - db[k - 1]

    def mean_energy(self, s: float, e: float) -> float:
        a, b = int(s), max(int(s) + 1, int(e))
        vals = self.energy[a:b]
        return sum(vals) / len(vals) if vals else 0.0

    def holds_key(self, s: float, e: float) -> list[str]:
        out = []
        if self.hook and s - BOUNDARY_SEC <= self.hook[0] < e - DROP_TAIL_SEC:
            out.append("hook")
        if any(s + DROP_LEAD_SEC <= d <= e - DROP_TAIL_SEC for d in self.drops) or any(
            abs(d - s) <= BOUNDARY_SEC for d in self.drops
        ):
            out.append("drop")
        return out

    def score(self, i: int, j: int, length: float) -> float:
        s, e = self.downbeats[i], self.downbeats[j]
        dur = e - s
        sc = 0.0
        if self.hook:
            h0, h1 = self.hook
            cov = _overlap(s, e, h0, h1) / min(h1 - h0, dur)
            sc += W_HOOK * max(self.hook_conf, 0.5) * cov
        if any(s + DROP_LEAD_SEC <= d <= e - DROP_TAIL_SEC for d in self.drops):
            sc += W_DROP
        elif any(abs(d - s) <= BOUNDARY_SEC for d in self.drops):
            sc += 0.75 * W_DROP  # starting right on the drop also works, mostly for short cuts
        sc += W_ENERGY * self.mean_energy(s, e)
        if (j - i) % 4 == 0:
            sc += W_PHRASE
        if any(abs(b - s) <= BOUNDARY_SEC for b in self.boundaries):
            sc += W_BOUNDARY
        if any(a + LYRIC_EDGE_SEC < e < b - LYRIC_EDGE_SEC for a, b in self.lyrics):
            sc -= W_MID_LYRIC
        sc -= W_LENGTH * abs(dur - length) / length
        return sc


def _segment(t: _Track, i: int, j: int, contains: list[str], short: bool) -> dict:
    s, e = t.downbeats[i], t.downbeats[j]
    return {
        "start": round(s, 3),
        "end": round(e, 3),
        "duration_sec": round(e - s, 3),
        "bars": j - i,
        "contains": contains,
        "short": short,
    }


def pick_segment(analysis: dict, length: float) -> dict | None:
    """Best segment of about `length` seconds; None with fewer than two downbeats or a
    length shorter than one bar."""
    t = analysis if isinstance(analysis, _Track) else _Track(analysis)
    db = t.downbeats
    if len(db) < 2:
        return None

    fits: list[tuple[int, int]] = []
    for i in range(len(db)):
        for j in range(i + 1, len(db)):
            dur = db[j] - db[i]
            if dur > length + END_OVER_SEC:
                break
            if dur >= length - t.bar(j):
                fits.append((i, j))

    if not fits:  # track (or its downbeat grid) is shorter than the ad
        spans = [
            (i, j)
            for i in range(len(db))
            for j in range(i + 1, len(db))
            if db[j] - db[i] <= length + END_OVER_SEC
        ]
        if not spans:  # even one bar is longer than the slot
            return None
        i, j = max(spans, key=lambda p: (db[p[1]] - db[p[0]], t.mean_energy(db[p[0]], db[p[1]])))
        return _segment(t, i, j, t.holds_key(db[i], db[j]), short=True)

    keyed = [p for p in fits if t.holds_key(db[p[0]], db[p[1]])]
    pool = keyed or fits
    i, j = max(pool, key=lambda p: t.score(p[0], p[1], length))
    return _segment(t, i, j, t.holds_key(db[i], db[j]), short=False)


def pick_segments(analysis: dict, lengths: Iterable[float] = LENGTHS) -> dict[str, dict]:
    """{"30": segment, "15": segment, "6": segment}; a length with no segment is left out."""
    t = _Track(analysis)
    out: dict[str, dict] = {}
    for length in lengths:
        seg = pick_segment(t, float(length))
        if seg is not None:
            out[f"{float(length):g}"] = seg
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="offbeat_audio.adsegments",
        description="Pick the best 30/15/6 s ad segments (downbeat to downbeat, holding the "
        "hook or the drop) from an audio analysis JSON. Prints {length: {start, end, ...}}.",
    )
    parser.add_argument("analysis", type=Path, help="audio_analysis JSON")
    parser.add_argument(
        "--lengths", type=float, nargs="+", default=list(LENGTHS), help="seconds (default: 30 15 6)"
    )
    parser.add_argument("-o", "--out", type=Path, help="output JSON path (default: stdout)")
    args = parser.parse_args(argv)
    if not args.analysis.is_file():
        parser.error(f"analysis file not found: {args.analysis}")
    if any(x <= 0 for x in args.lengths):
        parser.error("lengths must be positive")

    analysis = json.loads(args.analysis.read_text(encoding="utf-8"))
    segs = pick_segments(analysis, args.lengths)
    text = json.dumps(segs, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n")
    else:
        sys.stdout.write(text + "\n")
    for k, s in segs.items():
        print(
            f"{k}s: {s['start']:.2f}-{s['end']:.2f} ({s['duration_sec']:.2f}s, {s['bars']} bars)"
            f" {'+'.join(s['contains']) or 'no hook/drop'}{' SHORT' if s['short'] else ''}",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
