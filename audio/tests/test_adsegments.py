import json
from pathlib import Path

import pytest
from offbeat_audio import adsegments
from offbeat_audio.adsegments import END_OVER_SEC, pick_segment, pick_segments

MOCK = Path(__file__).resolve().parents[2] / "contracts" / "mocks" / "audio_analysis.mock.json"


def grid(bpm=120.0, duration=120.0, **extra):
    """Analysis with a steady 4/4 grid; energy 0.2 everywhere unless given."""
    bar = 4 * 60.0 / bpm
    downbeats = [round(i * bar, 4) for i in range(int(duration / bar) + 1)]
    a = {
        "duration_sec": duration,
        "bpm": bpm,
        "beats": [],
        "downbeats": downbeats,
        "sections": [],
        "hook": {"start": 0, "end": 0, "confidence": 0},
        "drops": [],
        "lyrics": [],
        "energy_per_sec": [{"sec": s, "energy": 0.2, "mood": "calm"} for s in range(int(duration))],
    }
    a.update(extra)
    return a


def check_on_grid(a, seg, length):
    db = a["downbeats"]
    assert any(abs(seg["start"] - d) < 1e-3 for d in db)
    assert any(abs(seg["end"] - d) < 1e-3 for d in db)
    assert seg["duration_sec"] <= length + END_OVER_SEC
    assert seg["end"] > seg["start"]


def test_all_lengths_on_downbeats_and_hold_the_hook():
    a = grid(hook={"start": 60.0, "end": 76.0, "confidence": 0.9})
    segs = pick_segments(a)
    assert list(segs) == ["30", "15", "6"]
    for k, seg in segs.items():
        check_on_grid(a, seg, float(k))
        assert seg["start"] - 0.15 <= 60.0 < seg["end"]
        assert "hook" in seg["contains"]
        assert not seg["short"]
    # at 120 bpm (2 s bars) every length fits exactly
    assert [segs[k]["duration_sec"] for k in segs] == [30.0, 14.0, 6.0]


def test_never_longer_than_the_slot():
    a = grid(bpm=103.0, duration=170.0, hook={"start": 34.95, "end": 53.6, "confidence": 0.6})
    segs = pick_segments(a)
    bar = 4 * 60 / 103
    for k, seg in segs.items():
        check_on_grid(a, seg, float(k))
        assert seg["duration_sec"] >= float(k) - bar - 1e-6


def test_drop_with_build_up_is_preferred_over_quiet_parts():
    energy = [{"sec": s, "energy": 0.9 if 80 <= s < 110 else 0.1, "mood": "x"} for s in range(120)]
    a = grid(drops=[80.0], energy_per_sec=energy)
    for k, seg in pick_segments(a).items():
        check_on_grid(a, seg, float(k))
        assert "drop" in seg["contains"]
        assert seg["start"] <= 80.0 < seg["end"]


def test_no_hook_no_drop_falls_back_to_energy():
    energy = [{"sec": s, "energy": 1.0 if 40 <= s < 70 else 0.0, "mood": "x"} for s in range(120)]
    seg = pick_segment(grid(energy_per_sec=energy), 30)
    assert seg["contains"] == []
    assert 38 <= seg["start"] <= 42


def test_avoids_ending_inside_a_sung_line():
    # The hook starts at 20; a line is sung from 33 to 37, over the downbeat at 34 and 36.
    a = grid(
        hook={"start": 20.0, "end": 40.0, "confidence": 0.9},
        lyrics=[{"start": 33.0, "end": 37.0, "text": "la la la"}],
    )
    seg = pick_segment(a, 15)
    assert not (33.2 < seg["end"] < 36.8)


def test_short_track():
    a = grid(duration=20.0, hook={"start": 4.0, "end": 12.0, "confidence": 0.8})
    seg = pick_segment(a, 30)
    assert seg["short"] is True
    assert seg["duration_sec"] == 20.0
    assert not pick_segment(a, 15)["short"]


def test_length_shorter_than_a_bar():
    a = grid(bpm=60.0, hook={"start": 8.0, "end": 24.0, "confidence": 0.9})  # 4 s bars
    assert pick_segment(a, 1) is None
    assert list(pick_segments(a, [1, 6])) == ["6"]


def test_too_few_downbeats():
    a = grid(duration=1.0)
    assert len(a["downbeats"]) == 1
    assert pick_segments(a) == {}


def test_mock_analysis():
    a = json.loads(MOCK.read_text())
    segs = pick_segments(a)
    assert set(segs) == {"30", "15", "6"}
    for k, seg in segs.items():
        check_on_grid(a, seg, float(k))


def test_cli(tmp_path, capsys):
    out = tmp_path / "segs.json"
    assert adsegments.main([str(MOCK), "--lengths", "15", "6", "-o", str(out)]) == 0
    segs = json.loads(out.read_text())
    assert list(segs) == ["15", "6"]
    assert set(segs["15"]) >= {"start", "end"}
    with pytest.raises(SystemExit):
        adsegments.main([str(MOCK), "--lengths", "0"])


def test_real_track_138_bpm():
    # Analysis numbers of a real 4:00 track at 138 BPM (lyric text removed).
    a = json.loads((Path(__file__).parent / "fixtures_adsegments_138bpm.json").read_text())
    segs = pick_segments(a)
    assert set(segs) == {"30", "15", "6"}
    h0 = a["hook"]["start"]
    for k, seg in segs.items():
        check_on_grid(a, seg, float(k))
        assert "hook" in seg["contains"]
        assert seg["start"] - 0.15 <= h0 < seg["end"]
        for line in a["lyrics"]:
            assert not (line["start"] + 0.2 < seg["end"] < line["end"] - 0.2)
    assert segs["30"]["duration_sec"] > 28.0
