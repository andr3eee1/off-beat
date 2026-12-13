"""The head over CLAP: using one (vibe.py) and training one (vibe_train.py)."""

import json

import numpy as np
import pytest
from offbeat_api import vibe, vibe_bench, vibe_train
from offbeat_api.vibe import Head, VibeError

MOODS = ["dark", "happy", "epic"]


class Clap:
    def __init__(self, name):
        self.name = name

    def audio(self, windows):
        return np.array([[w.mean(), 1.0, 0.0] for w in windows])

    def text(self, text):
        return np.array([0.0, 0.0, 2.0])


@pytest.fixture
def head_file(tmp_path, monkeypatch):
    path = tmp_path / "head.npz"
    layers = [(np.eye(3, 2), np.zeros(2)), (np.array([[0.0, 1.0], [1.0, 0.0]]), np.array([0, 0.5]))]
    Head(layers).save(path, "clap")
    monkeypatch.setenv("OFFBEAT_VIBE_HEAD", str(path))
    monkeypatch.setenv("OFFBEAT_VIBE_MODEL", "clap")
    return path


def test_head_layers(head_file):
    out = Head.load(head_file, "clap")([[3.0, 4.0, 0.0], [-3.0, 4.0, 0.0]])
    # length 1 first, the second layer swaps and only sees what is above zero
    expected = np.array([[0.8, 1.1], [0.8, 0.5]])
    assert out == pytest.approx(expected / np.linalg.norm(expected, axis=1, keepdims=True))


def test_an_index_names_its_head(head_file, monkeypatch):
    name = vibe.model_name()
    assert name.startswith("clap+head:")
    embedder = vibe.open_embedder(name, Clap)
    assert embedder.name == name and embedder.clap.name == "clap"
    assert embedder.audio([np.zeros(4), np.ones(4)]).shape == (2, 2)
    assert np.linalg.norm(embedder.text("x")) == pytest.approx(1)
    assert isinstance(vibe.open_embedder("clap", Clap), Clap)  # an index from before

    Head([(np.eye(3), np.zeros(3))]).save(head_file, "clap")  # trained again
    with pytest.raises(VibeError, match="index the songs again"):
        vibe.open_embedder(name, Clap)
    monkeypatch.delenv("OFFBEAT_VIBE_HEAD")
    assert vibe.model_name() == "clap"
    with pytest.raises(VibeError, match="index the songs again"):
        vibe.open_embedder(name, Clap)


def test_wrong_heads(head_file, tmp_path, monkeypatch):
    with pytest.raises(VibeError, match="trained for clap"):
        Head.load(head_file, "other")
    (tmp_path / "bad.npz").write_text("x")
    with pytest.raises(VibeError, match="cannot read"):
        Head.load(tmp_path / "bad.npz", "clap")
    monkeypatch.setenv("OFFBEAT_VIBE_HEAD", str(tmp_path / "none.npz"))
    with pytest.raises(VibeError, match="cannot read"):
        vibe.model_name()


def test_text_scores():
    songs = vibe_bench.Songs(
        ids=["a", "b", "c"],
        artists=np.array(["1", "2", "3"]),
        tags=[frozenset({"dark"}), frozenset({"happy"}), frozenset({"dark"})],
        vectors=np.array([[1.0, 0.0], [0.8, 0.6], [0.0, 1.0]]),
    )
    found = vibe_train.text_scores(songs, ["dark", "epic"], np.array([[1.0, 0.0], [1.0, 0.0]]))
    assert found[0] == pytest.approx((1 + 2 / 3) / 2) and np.isnan(found[1])


def test_training_finds_the_moods(tmp_path, capsys, monkeypatch):
    """The mood is a weak part of made-up vectors, under a lot of noise."""
    pytest.importorskip("torch")
    rng = np.random.default_rng(0)
    directions = rng.normal(size=(len(MOODS), 32))
    rows = []
    for n in range(240):
        split = ("train", "train", "validation", "test")[n % 4]
        song = rng.normal(size=32) * 4 + directions[n % 3] * 2.5
        rows += [(f"s{n}", f"{split}{n // 12}", MOODS[n % 3], split, song)] * 2
    ids, artists, tags, splits, vectors = (np.array(c) for c in zip(*rows, strict=True))
    path = tmp_path / "clap.npz"
    columns = {"ids": ids, "artists": artists, "tags": tags, "splits": splits}
    np.savez(path, vectors=vectors, model=np.array("clap"), **columns)

    class Words(Clap):
        def text(self, text):
            return np.ones(32) + (text == "dark music")

    monkeypatch.setattr(vibe_train, "STEPS", 300)
    assert vibe_train.main([str(path)], Words) == 0
    result = json.loads(capsys.readouterr().out)
    better = result["test"]["better_by"]["precision@10"]
    assert better["mean"] > better["margin"]
    assert Head.load(tmp_path / "head.npz", "clap")(vectors).shape == (480, vibe_train.SIZE)


def test_files_without_songs_to_test_on(tmp_path, capsys):
    path = tmp_path / "clap.npz"
    names = {n: np.array(["train"]) for n in ("ids", "artists", "tags", "splits")}
    np.savez(path, vectors=np.ones((1, 3)), model=np.array("clap"), **names)
    assert vibe_train.main([str(path)], Clap) == 1
    assert "validation" in capsys.readouterr().err
