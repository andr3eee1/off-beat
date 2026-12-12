import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest
from offbeat_render.batch import read_tags
from offbeat_render.media import Placement, pick_shots
from offbeat_render.sync import SR, Locator, features, match

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def song(sec: float, seed: int, bpm: float = 120.0) -> np.ndarray:
    """Chords, bass and drums on a beat grid, different notes for every seed."""
    r = np.random.default_rng(seed)
    t = np.arange(int(sec * SR)) / SR
    x = np.zeros_like(t)
    beat = 60 / bpm
    for i in range(int(sec / beat)):
        s, e = int(i * beat * SR), min(len(t), int((i + 2) * beat * SR))
        tt = t[s:e] - t[s]
        for f in 110 * 2 ** (r.integers(0, 24, size=3) / 12):
            x[s:e] += 0.2 * np.sin(2 * np.pi * f * t[s:e]) * np.exp(-1.5 * tt)
        x[s:e] += 0.1 * np.sin(2 * np.pi * 55 * 2 ** (r.integers(0, 12) / 12) * t[s:e])
        hit = 400 if i % 2 == 0 else 800
        x[s : s + hit] += 0.4 * r.standard_normal(hit) * np.exp(-np.arange(hit) / 200)
    return (x / np.abs(x).max() * 0.8).astype(np.float32)


TRACK = song(120, 3)
TRACK_F = features(TRACK)


def cut(start: float, sec: float = 10.0) -> np.ndarray:
    return TRACK[int(start * SR) : int((start + sec) * SR)]


@pytest.mark.parametrize("start", [0.0, 37.25, 88.37])
def test_a_cut_of_the_track_is_found_where_it_comes_from(start):
    noise = 0.01 * np.random.default_rng(0).standard_normal(10 * SR).astype(np.float32)
    found = match(TRACK_F, features(0.4 * cut(start) + noise))  # quieter, with hiss
    assert found is not None
    assert found[0] == pytest.approx(start, abs=0.011)


def test_another_song_at_the_same_tempo_is_not_placed():
    assert match(TRACK_F, features(song(10, 9))) is None


def test_another_tempo_and_noise_are_not_placed():
    assert match(TRACK_F, features(song(10, 11, bpm=128))) is None
    rng = np.random.default_rng(1)
    assert match(TRACK_F, features(0.1 * rng.standard_normal(10 * SR).astype(np.float32))) is None


def _wav(path: Path, x: np.ndarray) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return path


def _ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@needs_ffmpeg
def test_locator_places_a_music_video_cut_and_skips_a_silent_video(tmp_path):
    track = _wav(tmp_path / "track.wav", TRACK)
    sound = _wav(tmp_path / "cut.wav", cut(52.5, 8.0))
    mv = tmp_path / "mv.mp4"
    _ff("-f", "lavfi", "-i", "testsrc2=s=320x240:r=30:d=8", "-i", str(sound), "-shortest", str(mv))
    silent = tmp_path / "silent.mp4"
    _ff("-f", "lavfi", "-i", "testsrc2=s=320x240:r=30:d=8", str(silent))
    locator = Locator(track)
    assert locator.locate(mv) == pytest.approx(52.5, abs=0.03)  # aac adds a little delay
    assert locator.locate(silent) is None


# -- picking shots -----------------------------------------------------------------

MV, OTHER, ARTIST = Path("mv.mp4"), Path("crowd.mp4"), Path("artist.mp4")
LENGTHS = {MV: 30.0, OTHER: 30.0, ARTIST: 30.0}
SEG = [60] * 4  # four 2 s segments


def test_a_synced_video_plays_its_own_moment():
    # the music video holds the song from 40 s to 70 s; the clip runs 50-58 s, all sung,
    # and the only other video shows the artist too, so it may not fill in out of sync
    place = Placement(sync={MV: 40.0}, vocals=[(50.0, 58.0)])
    shots = pick_shots([("c", "base", SEG, 50.0)], [MV, ARTIST], LENGTHS, placement=place)["c"]
    assert [s.path for s in shots] == [MV] * 4
    assert [s.offset for s in shots] == [10.0, 12.0, 14.0, 16.0]


def test_the_artist_out_of_sync_stays_out_of_sung_segments():
    place = Placement(others={OTHER}, vocals=[(50.0, 54.0)])  # first two segments sung
    shots = pick_shots([("c", "base", SEG, 50.0)], [ARTIST, OTHER], LENGTHS, placement=place)["c"]
    assert [s.path for s in shots[:2]] == [OTHER, OTHER]
    assert ARTIST in [s.path for s in shots[2:]]


def test_untagged_videos_count_as_the_artist():
    place = Placement(others={OTHER}, vocals=[(0.0, 100.0)])
    shots = pick_shots([("c", "base", SEG, 50.0)], [MV, ARTIST, OTHER], LENGTHS, placement=place)
    assert {s.path for s in shots["c"]} == {OTHER}


def test_without_lyrics_the_artist_goes_anywhere():
    place = Placement(others={OTHER})
    shots = pick_shots([("c", "base", SEG, 50.0)], [ARTIST, OTHER], LENGTHS, placement=place)
    assert {s.path for s in shots["c"]} == {ARTIST, OTHER}


def test_nothing_allowed_falls_back_to_any_video():
    place = Placement(vocals=[(0.0, 100.0)])
    shots = pick_shots([("c", "base", SEG, 50.0)], [ARTIST], LENGTHS, placement=place)["c"]
    assert [s.path for s in shots] == [ARTIST] * 4


def test_a_synced_video_too_short_for_the_segment_is_used_freely():
    place = Placement(sync={MV: 40.0}, others={OTHER})
    lengths = {MV: 11.0, OTHER: 30.0}  # holds 40-51 s, the clip needs 50-58 s
    shots = pick_shots([("c", "base", SEG, 50.0)], [MV, OTHER], lengths, placement=place)["c"]
    for s in shots:
        if s.path == MV:
            assert s.offset <= 11.0 - 2.0  # a random start, not 10.0 + k * 2


def test_tags_are_read_by_file_name_and_default_to_the_artist():
    media = [Path("/job/media_01.mp4"), Path("/job/media_02.mp4"), Path("/job/media_03.mp4")]
    tags = {"media": {"media_02.mp4": {"subject": "other"}, "media_03.mp4": {"subject": "x"}}}
    assert read_tags(tags, media) == {Path("/job/media_02.mp4")}
    assert read_tags(None, media) == set()


def test_a_synced_video_alternates_with_free_footage_so_the_cuts_show():
    place = Placement(sync={MV: 40.0}, others={OTHER}, vocals=[(50.0, 58.0)])
    shots = pick_shots([("c", "base", SEG, 50.0)], [MV, OTHER], LENGTHS, placement=place)["c"]
    assert [s.path for s in shots] == [MV, OTHER, MV, OTHER]
    assert [s.offset for s in shots if s.path == MV] == [10.0, 14.0]
