import json
from pathlib import Path

import jsonschema
import librosa
import numpy as np
import pytest
import soundfile as sf
from offbeat_audio.__main__ import main
from offbeat_audio.analyze import SR, analyze, bpm_from_beats, track_beats

SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts/audio_analysis.schema.json").read_text()
)
BPM = 120.0
BEAT = 60.0 / BPM
DURATION = 20.0
FIRST_BAR = 0.5  # downbeats at 0.5, 2.5, 4.5, ...


def _hit(freq: float, length: float, sr: int) -> np.ndarray:
    t = np.arange(int(length * sr)) / sr
    return np.sin(2 * np.pi * freq * t) * np.exp(-t * 30)


def synth_track(sr: int = SR) -> np.ndarray:
    """4/4 at 120 bpm: kick + hi chord on beat 1, light tick on beats 2-4."""
    y = np.zeros(int(DURATION * sr))
    kick = _hit(55, 0.25, sr) + 0.5 * _hit(110, 0.25, sr)
    tick = 0.3 * _hit(3000, 0.05, sr)
    n = 0
    t = FIRST_BAR
    while t < DURATION - 0.3:
        i = int(t * sr)
        hit = kick if n % 4 == 0 else tick
        y[i : i + len(hit)] += hit
        t += BEAT
        n += 1
    return (y / np.abs(y).max() * 0.8).astype(np.float32)


@pytest.fixture(scope="module")
def result() -> dict:
    return analyze(synth_track(), SR)


def test_matches_schema(result):
    jsonschema.validate(result, SCHEMA)


def test_tempo_and_duration(result):
    assert result["duration_sec"] == pytest.approx(DURATION, abs=0.01)
    assert result["bpm"] == pytest.approx(BPM, rel=0.05)


def test_beats_on_grid(result):
    beats = np.array(result["beats"])
    assert len(beats) >= 30
    assert np.all(np.diff(beats) > 0)
    offset = (beats - FIRST_BAR) / BEAT
    assert np.abs(offset - np.round(offset)).max() * BEAT < 0.06


def test_downbeats_on_kick(result):
    downbeats = np.array(result["downbeats"])
    assert len(downbeats) >= 7
    assert set(downbeats) <= set(result["beats"])
    bars = (downbeats - FIRST_BAR) / (4 * BEAT)
    assert np.abs(bars - np.round(bars)).max() * 4 * BEAT < 0.06


def test_hook_inside_track(result):
    hook = result["hook"]
    assert 0 <= hook["start"] < hook["end"] <= result["duration_sec"]


def test_silence_does_not_crash():
    out = analyze(np.zeros(SR * 3, dtype=np.float32), SR)
    jsonschema.validate(out, SCHEMA)


def test_cli_writes_json_and_clicks(tmp_path):
    wav = tmp_path / "track.wav"
    sf.write(wav, synth_track(), SR)
    out = tmp_path / "out" / "analysis.json"
    clicks = tmp_path / "clicks.wav"
    assert main([str(wav), "-o", str(out), "--clicks", str(clicks), "--no-lyrics"]) == 0
    jsonschema.validate(json.loads(out.read_text()), SCHEMA)
    assert clicks.stat().st_size > 0


@pytest.mark.parametrize("bpm", [121.0, 125.0, 138.0])
def test_bpm_between_librosa_tempo_steps(bpm):
    # librosa's tempo estimate can only say 117.45, 123.05, 129.2 or 136.0 around here;
    # the reported bpm must follow the beats instead (#103).
    sr = 22050
    clicks = librosa.clicks(
        times=np.arange(0.5, 40.0, 60.0 / bpm), sr=sr, length=sr * 41, click_freq=1500.0
    )
    reported, beats = track_beats(clicks.astype(np.float32), sr)
    assert reported == pytest.approx(bpm, abs=0.6)
    assert len(beats) > 60


def test_bpm_from_few_beats_keeps_fallback():
    assert bpm_from_beats(np.array([0.5, 1.0, 1.5]), 123.05) == 123.05
