import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from conftest import ff, needs_ffmpeg
from offbeat_render.adsync import (
    key_moment,
    main,
    pick_scene,
    probe_video,
    scene_changes,
    sync_to_ad,
)

RATE = 44100
ENERGY = [{"sec": s, "energy": 0.9 if s == 26 else 0.3, "mood": "x"} for s in range(40)]
SONG = {"downbeats": [i * 2.0 for i in range(20)], "drops": [], "energy_per_sec": ENERGY}


def test_the_key_moment_is_the_drop_then_the_strongest_downbeat():
    assert key_moment({**SONG, "drops": [5.0, 21.0, 30.0]}, 10.0, 40.0) == (21.0, "drop")
    assert key_moment(SONG, 10.0, 40.0) == (26.0, "downbeat")
    assert key_moment({"downbeats": [12.0, 14.0]}, 10.0, 40.0) == (12.0, "start")
    assert key_moment({}, 10.0, 40.0) == (10.0, "start")


def test_the_biggest_cut_wins_and_ties_go_to_the_one_nearest_the_segment():
    changes = [{"at": 0.5, "score": 1.0}, {"at": 9.7, "score": 0.95}, {"at": 14.0, "score": 0.5}]
    assert pick_scene(changes, 14.0)["at"] == 9.7  # 0.5 and 9.7 tie, 14.0 is too small
    assert pick_scene(changes, 1.0)["at"] == 0.5
    assert pick_scene([{"at": 3.0, "score": 0.2}, {"at": 8.0, "score": 0.6}], 3.0)["at"] == 8.0
    assert pick_scene([], 3.0) is None


def test_without_an_ad_nothing_is_synced(tmp_path):
    assert sync_to_ad(SONG, tmp_path / "t.wav", (0.0, 30.0), None, tmp_path / "o.mp4") is None
    assert not (tmp_path / "o.mp4").exists()


@pytest.fixture(scope="module")
def ad(tmp_path_factory):
    """7 s at 25 fps, 640x360: red, a hard cut to blue at 2.0 s, a softer one at 5.0 s."""
    d = tmp_path_factory.mktemp("ad")
    out = d / "ad.mp4"
    graph = (
        "color=c=red:s=640x360:r=25:d=2,format=yuv420p[a];"
        "color=c=blue:s=640x360:r=25:d=3,format=yuv420p[b];"
        "color=c=0x8000ff:s=640x360:r=25:d=2,format=yuv420p[c];"
        "[a][b][c]concat=n=3:v=1:a=0"
    )
    ff("-f", "lavfi", "-i", graph, "-f", "lavfi", "-i", "sine=frequency=1000:duration=7", out)
    return out


@pytest.fixture(scope="module")
def burst(tmp_path_factory):
    """40 s of silence with a 0.3 s tone starting at 20.0 s, the drop."""
    out = tmp_path_factory.mktemp("track") / "track.wav"
    expr = "if(gte(t\\,20)*lt(t\\,20.3)\\,0.8*sin(2*PI*440*t)\\,0)"
    ff("-f", "lavfi", "-i", f"aevalsrc={expr}:s={RATE}:d=40", str(out))
    return out


def _onset(path: Path) -> float:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-ac", "1", "-ar", str(RATE)]
        + ["-f", "s16le", "-"],
        capture_output=True,
        check=True,
    ).stdout
    x = np.abs(np.frombuffer(raw, np.int16).astype(float) / 32768)
    return float(np.argmax(x > 0.1) / RATE)


@needs_ffmpeg
def test_scene_changes_find_the_hard_cut_first(ad):
    changes = scene_changes(ad)
    big = max(changes, key=lambda c: c["score"])
    assert big["at"] == pytest.approx(2.0, abs=0.04)
    assert any(c["at"] == pytest.approx(5.0, abs=0.04) for c in changes)


@needs_ffmpeg
@pytest.mark.parametrize(("drop", "segment"), [(20.0, (10.0, 40.0)), (1.0, (0.0, 30.0))])
def test_the_drop_lands_on_the_biggest_cut(ad, burst, tmp_path, drop, segment):
    track = burst
    if drop != 20.0:  # the drop near the track start: silence before the music
        track = tmp_path / "early.wav"
        ff("-i", str(burst), "-af", "atrim=start=19,asetpts=PTS-STARTPTS", str(track))
    song = {**SONG, "drops": [drop]}
    out = tmp_path / "synced.mp4"
    result = sync_to_ad(song, track, segment, ad, out)
    assert result["key"] == "drop" and result["scene_at"] == pytest.approx(2.0, abs=0.04)
    assert result["audio_start"] == pytest.approx(drop - result["scene_at"])
    # within one frame (25 fps) of the cut
    assert _onset(out) == pytest.approx(result["scene_at"], abs=1 / 25)
    src, got = probe_video(ad), probe_video(out)
    assert (got["width"], got["height"]) == (src["width"], src["height"])
    assert got["duration"] == pytest.approx(src["duration"], abs=0.05)


@needs_ffmpeg
def test_cli_prints_the_sync(ad, burst, tmp_path, capsys):
    analysis = tmp_path / "a.json"
    analysis.write_text(json.dumps({**SONG, "drops": [20.0]}))
    out = tmp_path / "s.mp4"
    argv = [str(analysis), str(burst), str(ad), "--start", "10", "--end", "40", "-o", str(out)]
    assert main(argv) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["path"] == str(out) and result["key_at"] == 20.0
