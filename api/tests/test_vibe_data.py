"""The Jamendo vectors with made-up archives and a fake model."""

import hashlib
import io
import json
import tarfile

import numpy as np
import pytest
from offbeat_api import vibe, vibe_bench, vibe_data
from test_vibe import FakeEmbedder

HEAD = "TRACK_ID\tARTIST_ID\tALBUM_ID\tPATH\tDURATION\tTAGS\n"


def song(n, artist, *tags):
    moods = "\t".join(f"mood/theme---{t}" for t in tags)
    return f"track_{n}\tartist_{artist}\talbum_1\t0{n}/{n}.mp3\t60.0\t{moods}\n"


def write_tar(folder, name, files):
    (folder / "tars").mkdir(exist_ok=True)
    with tarfile.open(folder / "tars" / name, "w") as tar:
        for file, data in files.items():
            info = tarfile.TarInfo(file)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


@pytest.fixture
def folder(tmp_path, monkeypatch):
    lists = {
        "train": song(1, "a", "dark"),
        "validation": song(2, "b", "happy"),
        "test": song(3, "c", "dark", "epic") + song(4, "d", "dark"),
    }
    for split, lines in lists.items():
        (tmp_path / f"autotagging_moodtheme-{split}.tsv").write_text(HEAD + lines)
    files = {f"0{n}/{n}.low.mp3": f"0.{n}".encode() for n in (1, 2, 3, 4)}
    sums = [f"{hashlib.sha256(d).hexdigest()} {f}\n" for f, d in files.items()]
    (tmp_path / vibe_data.SUMS).write_text("".join(sums))
    write_tar(tmp_path, "00.tar", dict(list(files.items())[:3]) | {"../evil.low.mp3": b"0.5"})

    def fake_load(path):  # 25 s: three windows
        try:
            return np.full(25 * vibe.SR, float(path.read_text()), dtype=np.float32)
        except ValueError:
            raise vibe.VibeError(f"cannot read {path.name}") from None

    monkeypatch.setattr(vibe_data, "load_audio", fake_load)
    return tmp_path


def test_vectors_for_the_benchmark(folder, capsys):
    model = FakeEmbedder("lab/fake")
    assert vibe_data.main([str(folder)], lambda name: model) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["songs"] == {"train": 1, "validation": 1, "test": 1}
    assert (result["windows"], result["errors"], model.calls) == (9, [], 3)
    assert not list(folder.parent.glob("evil*"))

    songs = vibe_bench.load(folder / "clap.npz", "all")
    assert songs.ids == ["track_1", "track_2", "track_3"]
    assert songs.tags[2] == {"dark", "epic"}
    assert songs.paths[0].endswith("track_1.mp3")

    # one more archive: only its song is computed
    write_tar(folder, "01.tar", {"04/4.low.mp3": b"0.4"})
    assert vibe_data.build(folder, model)["songs"]["test"] == 2
    assert model.calls == 4


def test_damaged_song(folder, capsys):
    write_tar(folder, "01.tar", {"04/4.low.mp3": b"0.9"})
    assert vibe_data.main([str(folder)], FakeEmbedder) == 1
    assert "04/4.low.mp3 in 01.tar is damaged" in capsys.readouterr().err


def test_a_song_that_cannot_be_read_is_skipped(folder, monkeypatch):
    load = vibe_data.load_audio

    def broken(path):
        if path.name == "track_2.mp3":
            raise vibe.VibeError("cannot read track_2.mp3")
        return load(path)

    monkeypatch.setattr(vibe_data, "load_audio", broken)
    result = vibe_data.build(folder, FakeEmbedder())
    assert result["errors"] == ["cannot read track_2.mp3"]
    assert result["songs"]["validation"] == 0


def test_artist_in_two_splits(folder):
    path = folder / "autotagging_moodtheme-test.tsv"
    path.write_text(path.read_text() + song(5, "a", "dark"))
    with pytest.raises(vibe.VibeError, match="artist_a is in two splits"):
        vibe_data.build(folder, FakeEmbedder())


def test_missing_files(folder, capsys):
    (folder / "tars" / "00.tar").unlink()
    assert vibe_data.main([str(folder)], FakeEmbedder) == 1
    assert "no archives" in capsys.readouterr().err
    (folder / vibe_data.SUMS).unlink()
    assert vibe_data.main([str(folder)], FakeEmbedder) == 1
    assert "is missing" in capsys.readouterr().err
