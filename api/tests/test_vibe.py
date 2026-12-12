"""Vibe search with a fake embedder: no torch, model download or ffmpeg needed."""

import json

import numpy as np
import pytest
from offbeat_api import vibe


class FakeEmbedder:
    """Audio vectors come from the window's level, text vectors from a keyword."""

    def __init__(self, name="fake"):
        self.name = name
        self.calls = 0

    def audio(self, windows):
        self.calls += 1
        return np.array([[abs(w).mean(), 1 - abs(w).mean()] for w in windows])

    def text(self, text):
        return np.array([1.0, 0.0]) if "loud" in text else np.array([0.0, 1.0])


@pytest.fixture
def tracks(tmp_path, monkeypatch):
    """A folder where each "track" file holds its level as text."""
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))

    def fake_load(path):
        try:
            return np.full(vibe.SR, float(path.read_text()), dtype=np.float32)
        except ValueError as e:
            raise vibe.VibeError(f"cannot read {path.name}") from e

    monkeypatch.setattr(vibe, "load_audio", fake_load)
    folder = tmp_path / "tracks"
    folder.mkdir()
    for name, level in [("quiet", 0.1), ("middle", 0.5), ("loud", 0.9)]:
        (folder / f"{name}.mp3").write_text(str(level))
    (folder / "notes.txt").write_text("not a track")
    return folder


def names(results):
    return [r["track"] for r in results]


def test_windows_cover_the_whole_track():
    size = vibe.WINDOW_SEC * vibe.SR
    y = np.arange(size * 18, dtype=np.float32)
    windows = vibe.split_windows(y)
    assert len(windows) == vibe.WINDOWS
    assert all(len(w) == size for w in windows)
    assert windows[0][0] == y[0] and windows[-1][-1] == y[-1]


def test_short_track_is_one_window():
    assert [len(w) for w in vibe.split_windows(np.zeros(100))] == [100]


def test_text_search_ranks_tracks(tracks):
    emb = FakeEmbedder()
    index, errors = vibe.build_index(tracks, emb)
    assert errors == []
    assert names(index.search(emb.text("loud"))) == ["loud", "middle", "quiet"]
    assert names(index.search(emb.text("calm"), top=1)) == ["quiet"]


def test_unchanged_tracks_are_not_embedded_again(tracks):
    first, _ = vibe.build_index(tracks, FakeEmbedder())
    (tracks / "quiet.mp3").write_text("0.95")
    (tracks / "middle.mp3").unlink()
    emb = FakeEmbedder()
    index, _ = vibe.build_index(tracks, emb, first)
    assert emb.calls == 1
    assert names(index.search(emb.text("loud"))) == ["quiet", "loud"]


def test_other_model_rebuilds_everything(tracks):
    first, _ = vibe.build_index(tracks, FakeEmbedder())
    emb = FakeEmbedder("other")
    vibe.build_index(tracks, emb, first)
    assert emb.calls == 3


def test_unreadable_track_is_reported_not_fatal(tracks):
    (tracks / "broken.wav").write_text("garbage")
    index, errors = vibe.build_index(tracks, FakeEmbedder())
    assert len(index.paths) == 3
    assert errors == ["cannot read broken.wav"]


def test_cli_index_then_search(tracks, capsys):
    assert vibe.main(["index", str(tracks)], FakeEmbedder) == 0
    assert json.loads(capsys.readouterr().out)["tracks"] == 3

    assert vibe.main(["search", "--text", "loud", "--top", "2"], FakeEmbedder) == 0
    assert names(json.loads(capsys.readouterr().out)["results"]) == ["loud", "middle"]

    # the query song is left out of its own results
    assert vibe.main(["search", "--song", str(tracks / "loud.mp3")], FakeEmbedder) == 0
    assert names(json.loads(capsys.readouterr().out)["results"]) == ["middle", "quiet"]


def test_cli_errors_are_readable(tracks, tmp_path, capsys):
    assert vibe.main(["search", "--text", "loud"], FakeEmbedder) == 1
    assert "run the index command first" in capsys.readouterr().err
    empty = tmp_path / "empty"
    empty.mkdir()
    assert vibe.main(["index", str(empty)], FakeEmbedder) == 1
    assert "no usable tracks" in capsys.readouterr().err
