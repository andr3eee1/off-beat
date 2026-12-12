import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from conftest import needs_ffmpeg
from offbeat_render.adcuts import FADE_IN, FADE_OUT, cut_ads, cut_command, main

RATE = 44100


def _samples(path: Path) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(RATE)]
        + ["-f", "s16le", "-acodec", "pcm_s16le", "-"],
        capture_output=True,
        check=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(float) / 32768


def _peak(x: np.ndarray, t0: float, t1: float) -> float:
    return float(np.abs(x[int(t0 * RATE) : int(t1 * RATE)]).max())


def test_command_trims_sample_accurately_and_fades_inside_the_cut():
    cmd = cut_command(Path("t.wav"), 12.0, 42.0, Path("o.mp3"))
    af = cmd[cmd.index("-af") + 1]
    assert "atrim=start=12.000000:end=42.000000" in af
    assert "afade=t=in:st=0:d=0.010000" in af
    assert "afade=t=out:st=29.850000:d=0.150000" in af
    assert "-ss" not in cmd and "libmp3lame" in cmd


def test_fades_shrink_on_tiny_cuts_and_bad_input_is_refused():
    af = cut_command(Path("t.wav"), 0.0, 0.2, Path("o.wav"))
    assert "d=0.050000" in af[af.index("-af") + 1]
    with pytest.raises(ValueError):
        cut_command(Path("t.wav"), 0.0, 1.0, Path("o.ogg"))
    with pytest.raises(ValueError):
        cut_ads(Path("t.wav"), {"6": {"start": 5.0, "end": 4.0}}, Path("x"))


@needs_ffmpeg
def test_wav_cuts_have_exact_length_and_quiet_ends(assets, tmp_path):
    segments = {"30": {"start": 4.0, "end": 34.0}, "15": [16.0, 31.0], 6: {"start": 18, "end": 24}}
    result = cut_ads(assets / "track.wav", segments, tmp_path, fmt="wav")
    assert set(result) == {"30", "15", "6"}
    for key, want in (("30", 30.0), ("15", 15.0), ("6", 6.0)):
        cut = result[key]
        assert cut["duration_sec"] == want
        x = _samples(Path(cut["path"]))
        assert abs(len(x) / RATE - want) < 2 / RATE
        full = _peak(x, 1.0, 2.0)
        assert full > 0.1
        # starts and ends near silence: no click at either edge
        assert abs(x[0]) < 0.05 * full and np.abs(x[-20:]).max() < 0.05 * full
        # the fades are short: full level right after the fade-in, and until the fade-out
        assert _peak(x, FADE_IN, FADE_IN + 0.02) > 0.9 * full
        assert _peak(x, want - FADE_OUT - 0.05, want - FADE_OUT) > 0.9 * full


@needs_ffmpeg
def test_cli_writes_mp3_cuts_from_json_and_flags(assets, tmp_path, capsys):
    seg_file = tmp_path / "segments.json"
    seg_file.write_text(json.dumps({"30": {"start": 4.0, "end": 34.0}}))
    out = tmp_path / "cuts"
    code = main([str(assets / "track.wav"), str(seg_file), "--cut", "6=18:24", "-o", str(out)])
    assert code == 0
    result = json.loads(capsys.readouterr().out)
    assert sorted(result) == ["30", "6"]
    for key, want in (("30", 30.0), ("6", 6.0)):
        path = Path(result[key]["path"])
        assert path == out / f"cut_{key}s.mp3"
        # mp3 adds a few ms of encoder padding at most
        assert abs(len(_samples(path)) / RATE - want) < 0.06


def test_cli_needs_segments(tmp_path):
    track = tmp_path / "t.wav"
    track.write_bytes(b"")
    with pytest.raises(SystemExit):
        main([str(track), "-o", str(tmp_path)])
