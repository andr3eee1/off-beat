"""The vibe map: places, neighbours and the page."""

import json
import re
import shutil

import numpy as np
import pytest
from offbeat_api import catalogue as catalogues
from offbeat_api import mock, vibe, vibe_map
from offbeat_api.vibe_map import Dot, layout, nearest, page


def clusters(count=3, each=20, size=32):
    rng = np.random.default_rng(1)
    middles = np.repeat(rng.normal(size=(count, size)), each, axis=0)
    return vibe.unit(middles + rng.normal(size=middles.shape) * 0.3)


def data(html):
    return json.loads(re.search(r"^const \{songs, groups, coloured\} = (.*);$", html, re.M)[1])


def test_songs_that_are_alike_sit_together():
    places = layout(clusters())
    assert places.min() >= -1e-9 and places.max() <= 1 + 1e-9
    of = np.repeat(np.arange(3), 20)
    apart = np.linalg.norm(places[:, None] - places[None], axis=2)
    np.fill_diagonal(apart, np.inf)
    assert (of[apart.argmin(axis=1)] == of).all()


@pytest.mark.parametrize("count", [2, 3, 7, 8, 9])
def test_few_or_equal_songs_still_have_places(count):
    for vectors in (clusters(1, count), np.ones((count, 1)), np.ones((count, 4)) / 2):
        assert np.isfinite(layout(vectors)).all()


def test_neighbours_come_from_the_vectors():
    vectors = np.array([[1.0, 0.0], [0.6, 0.8], [0.8, 0.6]])
    assert nearest(vectors)[0] == [[2, 0.8], [1, 0.6]]


def test_page_is_safe_and_folds_groups():
    dots = [Dot(f"</script><b>{n}", "A", f"g{n % 5}", ["x"]) for n in range(10)]
    html = page(dots, clusters(2, 5), "Energy")
    assert html.count("</script>") == 1
    found = data(html)
    assert found["groups"] == ["g0", "g1", "g2"] and found["songs"][3]["title"] == "</script><b>3"
    assert all(len(s["near"]) == 5 for s in found["songs"])
    with pytest.raises(vibe.VibeError, match="at least 2"):
        page(dots[:1], np.ones((1, 2)), "Energy")


def test_catalogue(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    folder = tmp_path / "catalogue"
    folder.mkdir()
    shutil.copy(mock.REPO_ROOT / "api" / "catalogue.example.json", folder / catalogues.FILE)
    assert vibe_map.main(["catalogue"]) == 1  # no index yet
    songs = catalogues.load(folder)
    paths = [str(songs.audio(t)) for t in songs.tracks][:-1]
    vectors = clusters(1, len(paths)).astype(np.float32)
    vibe.Index("clap", paths, ["x"] * len(paths), vectors).save(catalogues.index_path())
    capsys.readouterr()
    assert vibe_map.main(["catalogue"]) == 0
    said = capsys.readouterr()
    assert f"{songs.tracks[-1].id} is not indexed" in said.err
    found = data((tmp_path / "vibe" / "map.html").read_text(encoding="utf-8"))
    assert [s["title"] for s in found["songs"]] == [t.title for t in songs.tracks[:-1]]


def test_vectors(tmp_path, capsys):
    rows = {"ids": ["a", "b", "c"], "artists": ["1", "2", "3"], "splits": ["test"] * 3}
    tags = np.array(["dark|epic", "epic", "epic|happy"])
    columns = {k: np.array(v) for k, v in rows.items()}
    np.savez(tmp_path / "v.npz", vectors=clusters(1, 3), tags=tags, **columns)
    out = tmp_path / "new" / "map.html"
    assert vibe_map.main(["vectors", str(tmp_path / "v.npz"), "--out", str(out)]) == 0
    found = data(out.read_text(encoding="utf-8"))
    assert found["groups"] == ["epic"] and found["songs"][0]["tags"] == ["epic", "dark"]
