"""The vibe benchmark on made-up songs whose right answers are known."""

import json

import numpy as np
import pytest
from offbeat_api import vibe_bench
from offbeat_api.vibe import VibeError

MOODS = ["happy", "dark", "epic", "calm"]


def write(path, vectors, **change):
    """60 songs by 30 artists: two per artist, with the same mood."""
    n = len(vectors)
    rows = {
        "vectors": np.asarray(vectors, dtype=np.float32),
        "ids": np.array([f"s{i:03d}" for i in range(n)]),
        "artists": np.array([f"a{i // 2}" for i in range(n)]),
        "tags": np.array([MOODS[i // 2 % 4] for i in range(n)]),
        "splits": np.array(["test"] * n),
        "paths": np.array([str(path.parent / f"{i} <b>.mp3") for i in range(n)]),
    }
    rows.update(change)
    np.savez(path, **{k: v for k, v in rows.items() if v is not None})
    return path


@pytest.fixture
def perfect(tmp_path):
    return write(tmp_path / "perfect.npz", [np.eye(4)[i // 2 % 4] for i in range(60)])


@pytest.fixture
def artist_only(tmp_path):
    """Knows the artist and nothing about the mood."""
    return write(tmp_path / "artist.npz", [np.eye(30)[i // 2] for i in range(60)])


def test_perfect_and_random(perfect):
    result = vibe_bench.score([perfect])
    assert (result["songs"], result["artists"]) == (60, 30)
    for name in ("precision@10", "ndcg@10"):
        assert result[str(perfect)][name] == {"mean": 1.0, "margin": 0.0}
    # 12 to 14 of the 58 songs of others have the same mood
    assert result["random"]["precision@10"]["mean"] == pytest.approx(0.23, abs=0.04)


def test_knowing_the_artist_does_not_help(perfect, artist_only):
    result = vibe_bench.score([perfect, artist_only])
    worse = result[str(artist_only)]
    assert worse["precision@10"]["mean"] < 0.4
    assert worse["better_by"]["precision@10"]["mean"] < -0.6


def test_numbers_by_hand():
    shared = np.array([[-1, 1, 0.5, 0], [1, -1, 0, 0], [0.5, 0, -1, 0], [0, 0, 0, -1]])
    vectors = np.array([[1, 0], [0.1, 1], [0.8, 0.6], [1, 0.1]])  # nearest to 0: 3, 2, 1
    scores = vibe_bench.per_song(vectors, shared)
    discount = 1 / np.log2([2, 3, 4])
    assert scores[0] == pytest.approx(
        [2 / 3, (0.5 * discount[1] + discount[2]) / (discount[0] + 0.5 * discount[1])]
    )
    assert np.isnan(scores[3]).all()  # nobody shares a tag with it


def test_more_shared_tags_count_more():
    songs = vibe_bench.Songs(
        ids=["1", "2", "3"],
        artists=np.array(["a", "b", "c"]),
        tags=[frozenset({"dark", "epic"}), frozenset({"dark", "epic"}), frozenset({"dark"})],
        vectors=np.eye(3),
    )
    assert vibe_bench.shared_tags(songs)[0].tolist() == [-1, 1, 0.5]


def test_windows_become_one_song_and_the_split_is_kept(tmp_path):
    path = write(
        tmp_path / "w.npz",
        [[2, 0], [0, 1], [0, 1], [1, 0]],
        ids=np.array(["x", "x", "y", "z"]),
        artists=np.array(["a", "a", "b", "c"]),
        tags=np.array(["dark", "dark", "dark|epic", "dark"]),
        splits=np.array(["test", "test", "test", "train"]),
    )
    songs = vibe_bench.load(path)
    assert songs.ids == ["x", "y"]
    assert songs.vectors[0] == pytest.approx([2**-0.5, 2**-0.5])
    assert len(vibe_bench.load(path, "all").ids) == 3


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"tags": None}, "has no tags"),
        ({"splits": np.array(["train"] * 60)}, "no songs with tags"),
        ({"tags": np.array([""] * 60)}, "no songs with tags"),
        ({"ids": np.array(["x"])}, "same length"),
        ({"vectors": np.full((60, 2), np.nan)}, "numbers missing"),
        ({"artists": np.array(["one"] * 60)}, "different artists"),
    ],
)
def test_bad_files(tmp_path, capsys, change, words):
    path = write(tmp_path / "bad.npz", **{"vectors": np.ones((60, 2)), **change})
    assert vibe_bench.main(["score", str(path)]) == 1
    assert words in capsys.readouterr().err


def test_files_with_other_songs_are_not_compared(tmp_path, perfect, capsys):
    other = write(tmp_path / "other.npz", np.ones((58, 4)))
    assert vibe_bench.main(["score", str(perfect), str(other)]) == 1
    assert "same songs" in capsys.readouterr().err
    assert vibe_bench.main(["score", str(tmp_path / "none.npz")]) == 1


def test_people(tmp_path, perfect, capsys, monkeypatch):
    cut = {}
    monkeypatch.setattr(vibe_bench, "cut_song", lambda source, out: cut.update({out.name: source}))
    out = tmp_path / "triplets"
    assert vibe_bench.main(["triplets", str(perfect), "--out", str(out), "--count", "20"]) == 0
    page = (out / "index.html").read_text(encoding="utf-8")
    assert all(f'"{name}"' in page for name in cut) and "<b>" not in page
    triplets = json.loads((out / "triplets.json").read_text())
    songs = vibe_bench.load(perfect)
    tag, artist = (
        dict(zip(songs.ids, songs.tags, strict=True)),
        dict(zip(songs.ids, songs.artists, strict=True)),
    )
    right = ["b" if tag[t["a"]] == tag[t["b"]] else "c" for t in triplets]
    assert set(right) == {"b", "c"}  # the place does not give it away
    assert all(len({artist[t[k]] for k in "abc"}) == 3 for t in triplets)

    wrong = ["c" if r == "b" else "b" for r in right]
    skipped = [None] * 20
    files = []
    for n, answers in enumerate([right, right, [*wrong[:10], *right[10:]], skipped]):
        files.append(tmp_path / f"answers-{n}.json")
        files[-1].write_text(json.dumps(answers))
    capsys.readouterr()
    assert vibe_bench.main(["people", str(perfect), str(out), *map(str, files)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert (result["people"], result["triplets"], result["vectors_agree"]) == (4, 20, 1.0)
    assert result["people_agree"] == pytest.approx((10 * 2 / 3 + 10) / 20, abs=1e-4)
    with pytest.raises(VibeError, match="other triplets"):
        vibe_bench.compare_with_people(songs, triplets, [["b"]])
    with pytest.raises(VibeError, match="agree on"):
        vibe_bench.compare_with_people(songs, triplets, [right, wrong])
