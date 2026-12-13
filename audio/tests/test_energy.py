"""Drops and energy/mood on a synthetic EDM track with known drop positions."""

import json
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from offbeat_audio.analyze import SR, analyze
from offbeat_audio.energy import detect_drops, energy_per_sec, mood_for

SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts/audio_analysis.schema.json").read_text()
)
BPM = 128.0
BEAT = 60.0 / BPM
BAR = 4 * BEAT


def _hit(freq: float, length: float, decay: float) -> np.ndarray:
    t = np.arange(int(length * SR)) / SR
    return np.sin(2 * np.pi * freq * t) * np.exp(-t * decay)


def _bar(part: str, rng: np.random.Generator) -> np.ndarray:
    n = int(BAR * SR)
    t = np.arange(n) / SR
    pad = 0.05 * sum(np.sin(2 * np.pi * f * t) for f in (220.0, 277.2, 329.6))
    seg = pad.copy()
    if part == "intro":
        return 0.5 * seg
    if part == "build":
        # Hi-hat / snare roll, no kick or bass.
        hat = 0.15 * rng.standard_normal(int(0.04 * SR)) * np.exp(-np.arange(int(0.04 * SR)) / 200)
        for b in range(8):
            i = int(b * BEAT / 2 * SR)
            seg[i : i + len(hat)] += hat[: n - i]
        return seg
    # Drop: four-on-the-floor kick plus a sustained sub bass.
    kick = 0.9 * _hit(50, 0.3, 12) + 0.3 * _hit(100, 0.3, 20)
    for b in range(4):
        i = int(b * BEAT * SR)
        seg[i : i + len(kick)] += kick[: n - i]
    seg += 0.4 * np.sin(2 * np.pi * 55.0 * t)
    return seg


def edm_track() -> tuple[np.ndarray, list[float]]:
    rng = np.random.default_rng(0)
    form = ["intro"] * 8 + ["build"] * 8 + ["drop"] * 8 + ["build"] * 8 + ["drop"] * 8
    y = np.concatenate([_bar(p, rng) for p in form])
    return (0.5 * y / np.abs(y).max()).astype(np.float32), [16 * BAR, 32 * BAR]


@pytest.fixture(scope="module")
def edm():
    y, drops = edm_track()
    return y, drops, analyze(y, SR)


def test_drops_found_on_edm_track(edm):
    _, expected, result = edm
    jsonschema.validate(result, SCHEMA)
    assert len(result["drops"]) == len(expected), result["drops"]
    downbeats = np.array(result["downbeats"])
    for got, want in zip(result["drops"], expected, strict=True):
        # Drops sit on the downbeat grid (so the render side can cut on them), on the
        # downbeat nearest the real drop.
        assert got == downbeats[np.argmin(np.abs(downbeats - want))], (got, want)
        assert abs(got - want) < 2 * BEAT, (got, want)


def test_downbeats_on_bar_starts_after_kickless_intro(edm):
    _, _, result = edm
    downbeats = np.array(result["downbeats"])
    assert len(downbeats) > 0
    # Distance to the nearest true bar start (multiples of BAR).
    off = np.abs(downbeats - np.round(downbeats / BAR) * BAR)
    assert off.max() < 0.1, downbeats[off >= 0.1]


def test_energy_per_sec_covers_track_and_follows_loudness(edm):
    y, expected, result = edm
    energy = result["energy_per_sec"]
    assert [e["sec"] for e in energy] == list(range(int(np.ceil(len(y) / SR))))
    assert all(0.0 <= e["energy"] <= 1.0 for e in energy)
    intro_end = 8 * BAR
    drop_start, drop_end = expected[0], expected[0] + 8 * BAR
    intro = [e for e in energy if e["sec"] + 1 <= intro_end]
    drop = [e for e in energy if drop_start <= e["sec"] and e["sec"] + 1 <= drop_end]
    assert max(e["energy"] for e in intro) < min(e["energy"] for e in drop)
    assert {e["mood"] for e in intro} <= {"chill", "groove"}
    assert {e["mood"] for e in drop} <= {"hype", "explosive"}


def test_no_drops_on_steady_loop():
    rng = np.random.default_rng(1)
    y = np.concatenate([_bar("drop", rng) for _ in range(24)]).astype(np.float32)
    downbeats = np.arange(24) * BAR
    assert detect_drops(y, SR, downbeats, len(y) / SR) == []


def test_silence_and_empty():
    y = np.zeros(SR * 3, dtype=np.float32)
    assert detect_drops(y, SR, np.arange(0, 3, 0.5), 3.0) == []
    assert [e["energy"] for e in energy_per_sec(y, SR)] == [0.0, 0.0, 0.0]
    assert energy_per_sec(np.zeros(0, dtype=np.float32), SR) == []


@pytest.mark.parametrize(
    ("energy", "mood"), [(0.0, "chill"), (0.4, "groove"), (0.7, "hype"), (1.0, "explosive")]
)
def test_mood_bands(energy, mood):
    assert mood_for(energy) == mood


def test_drop_moves_to_the_hit_when_the_bar_line_is_a_beat_early():
    # Around a break the beat tracker can put every bar line a beat early: the drop is
    # then reported a beat before the kick and bass come back. With the beats, it moves.
    y, expected = edm_track()
    duration = len(y) / SR
    beats = np.arange(0, duration, BEAT)
    early = np.arange(BAR - BEAT, duration, BAR)
    on_bar_line = detect_drops(y, SR, early, duration)
    assert any(min(abs(d - w) for w in expected) > BEAT / 2 for d in on_bar_line), on_bar_line
    on_hit = detect_drops(y, SR, early, duration, beats)
    assert len(on_hit) == len(expected), on_hit
    for got, want in zip(on_hit, expected, strict=True):
        assert abs(got - want) < 0.05, (got, want)
        assert np.min(np.abs(beats - got)) < 1e-3  # still on the beat grid


def test_a_drop_on_the_right_bar_line_does_not_move():
    y, _ = edm_track()
    duration = len(y) / SR
    beats = np.arange(0, duration, BEAT)
    downbeats = np.arange(0, duration, BAR)
    assert detect_drops(y, SR, downbeats, duration, beats) == detect_drops(
        y, SR, downbeats, duration
    )
