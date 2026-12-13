"""Hook and section detection on three synthetic songs with known chorus positions."""

import json
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from offbeat_audio.analyze import SR, analyze
from offbeat_audio.structure import find_hook

SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts/audio_analysis.schema.json").read_text()
)

# Triads as MIDI notes, one chord per bar.
CHORDS = {
    "Am": [57, 60, 64],
    "F": [53, 57, 60],
    "C": [48, 52, 55],
    "G": [55, 59, 62],
    "Dm": [50, 53, 57],
    "E": [52, 56, 59],
    "Bb": [46, 50, 53],
    "Eb": [51, 55, 58],
}
PARTS = {
    # name: (chord per bar, level, has lead melody, has drums)
    "intro": (["Am", "Am", "F", "F"], 0.25, False, False),
    "verse": (["Am", "Am", "Dm", "E"] * 2, 0.45, False, True),
    "pre": (["F", "G", "F", "G"], 0.55, False, True),
    "chorus": (["C", "G", "Bb", "Eb"] * 2, 1.0, True, True),
    "bridge": (["Dm", "Dm", "E", "E", "Dm", "Dm", "E", "E"], 0.5, False, True),
    "outro": (["Am", "F", "Am", "F"], 0.25, False, False),
}
LEAD = [72, 74, 76, 79]


def _midi(n: int) -> float:
    return 440.0 * 2 ** ((n - 69) / 12)


def _tone(freq: float, length: float, sr: int, bright: float = 0.3) -> np.ndarray:
    t = np.arange(int(length * sr)) / sr
    wave = sum(bright**h * np.sin(2 * np.pi * freq * (h + 1) * t) for h in range(4))
    env = np.minimum(1.0, t / 0.02) * np.exp(-t * 1.5)
    return wave * env


def _hit(freq: float, length: float, sr: int) -> np.ndarray:
    t = np.arange(int(length * sr)) / sr
    return np.sin(2 * np.pi * freq * t) * np.exp(-t * 30)


def synth_song(form: list[str], bpm: float, sr: int = SR) -> tuple[np.ndarray, list[tuple]]:
    """Render a song; return audio and [(part, start_sec, end_sec)]."""
    beat = 60.0 / bpm
    bar = 4 * beat
    lead_bar = 0
    pieces, layout, t0 = [], [], 0.0
    for part in form:
        chords, level, lead, drums = PARTS[part]
        for ch in chords:
            seg = np.zeros(int(bar * sr))
            for note in CHORDS[ch]:
                seg += 0.3 * _tone(_midi(note), bar, sr)
            if lead:
                for b in range(4):
                    n = LEAD[(lead_bar + b) % len(LEAD)]
                    note = 0.5 * _tone(_midi(n), beat, sr, bright=0.6)
                    i = int(b * beat * sr)
                    seg[i : i + len(note)] += note[: len(seg) - i]
                lead_bar += 1
            if drums:
                kick = _hit(55, 0.25, sr) + 0.5 * _hit(110, 0.25, sr)
                tick = 0.3 * _hit(3000, 0.05, sr)
                for b in range(4):
                    h = kick if b in (0, 2) else tick
                    i = int(b * beat * sr)
                    seg[i : i + len(h)] += h[: len(seg) - i]
            pieces.append(level * seg)
        dur = len(chords) * bar
        layout.append((part, t0, t0 + dur))
        t0 += dur
    y = np.concatenate(pieces)
    return (y / np.abs(y).max() * 0.8).astype(np.float32), layout


SONGS = {
    "pop": (["intro", "verse", "chorus", "verse", "chorus", "outro"], 120.0),
    "bridge": (["verse", "chorus", "verse", "chorus", "bridge", "chorus"], 128.0),
    "pre_chorus": (
        ["intro", "verse", "pre", "chorus", "verse", "pre", "chorus", "outro"],
        100.0,
    ),
}


@pytest.fixture(scope="module", params=list(SONGS))
def song(request):
    form, bpm = SONGS[request.param]
    y, layout = synth_song(form, bpm)
    return analyze(y, SR), layout, bpm


LABEL = {"pre": "pre_chorus"}  # synth part name -> contract section label


def test_section_labels(song):
    result, layout, _ = song
    sections = result["sections"]
    assert [s["label"] for s in sections] == [LABEL.get(p, p) for p, _, _ in layout]
    for s, (_, start, _) in zip(sections, layout, strict=True):
        assert s["start"] == pytest.approx(start, abs=0.1)


def _overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def test_schema(song):
    result, _, _ = song
    jsonschema.validate(result, SCHEMA)


def test_hook_is_a_chorus(song):
    result, layout, bpm = song
    hook = result["hook"]
    span = (hook["start"], hook["end"])
    choruses = [(s, e) for p, s, e in layout if p == "chorus"]
    best = max(choruses, key=lambda c: _overlap(span, c))
    assert _overlap(span, best) >= 0.75 * (span[1] - span[0])
    assert abs(hook["start"] - best[0]) <= 4 * 60.0 / bpm + 0.1  # within one bar
    assert 7.0 <= span[1] - span[0] <= 20.0
    assert hook["confidence"] >= 0.5


def test_hook_on_downbeats(song):
    result, _, _ = song
    downbeats = np.array(result["downbeats"])
    assert np.min(np.abs(downbeats - result["hook"]["start"])) < 1e-3


def test_sections_cover_track_and_find_choruses(song):
    result, layout, _ = song
    sections = result["sections"]
    assert sections[0]["start"] == 0.0
    assert sections[-1]["end"] == pytest.approx(result["duration_sec"], abs=0.01)
    for a, b in zip(sections, sections[1:], strict=False):
        assert a["end"] == pytest.approx(b["start"])
        assert a["label"] != b["label"]
    chorus_time = sum(s["end"] - s["start"] for s in sections if s["label"] == "chorus")
    true_chorus = [(s, e) for p, s, e in layout if p == "chorus"]
    found = sum(
        _overlap((s["start"], s["end"]), c)
        for s in sections
        if s["label"] == "chorus"
        for c in true_chorus
    )
    true_total = sum(e - s for s, e in true_chorus)
    assert found >= 0.7 * true_total
    assert found >= 0.7 * chorus_time


def _bars(pattern: list[int], dims: int = 12, seed: int = 0) -> np.ndarray:
    """Unit feature rows: equal ids give equal rows, so repeats are exact."""
    rng = np.random.default_rng(seed)
    table = rng.normal(size=(max(pattern) + 1, dims))
    rows = table[pattern]
    return rows / np.linalg.norm(rows, axis=1, keepdims=True)


def test_hook_skips_first_and_last_15_seconds():
    # 40 bars of 2 s. A loud 8-bar part opens and closes the track (bars 0-7, 32-39);
    # the real chorus repeats in the middle (bars 12-19, 22-29), a little quieter.
    intro = list(range(100, 108))
    chorus = list(range(200, 208))
    pattern = intro + [1, 2, 3, 4] + chorus + [5, 6] + chorus + [7, 8] + intro
    chroma = _bars(pattern)
    timbre = _bars(pattern, seed=1)
    loud = np.array(
        [1.0] * 8 + [0.3] * 4 + [0.8] * 8 + [0.3] * 2 + [0.8] * 8 + [0.3] * 2 + [1.0] * 8
    )
    edges = np.arange(41) * 2.0

    start, length, _, occ = find_hook(chroma, timbre, loud, 2.0)
    assert start in (0, 32)  # without the rule the loud intro/outro wins

    start, length, _, occ = find_hook(chroma, timbre, loud, 2.0, edges)
    assert start in (12, 22)
    assert edges[start] >= 15.0 and edges[start + length] <= edges[-1] - 15.0
    assert {12, 22} <= set(occ)


def test_hook_short_track_falls_back_to_whole_search():
    # 12 bars of 2 s = 24 s: no 8-bar window keeps 15 s from both ends.
    pattern = [1, 2, 3, 4, 5, 6, 1, 2, 3, 4, 5, 6]
    chroma = _bars(pattern)
    timbre = _bars(pattern, seed=1)
    edges = np.arange(13) * 2.0
    start, length, _, _ = find_hook(chroma, timbre, np.ones(12), 2.0, edges)
    assert 0 <= start <= 12 - length
