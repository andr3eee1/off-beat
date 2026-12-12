import copy
import json
from pathlib import Path

import numpy as np
import pytest
from offbeat_api import catalogue, vibe
from offbeat_api.pipeline import StageError

EXAMPLE = Path(__file__).resolve().parents[1] / "catalogue.example.json"


class FakeEmbedder:
    def __init__(self, name="fake"):
        self.name = name
        self.calls = 0

    def audio(self, windows):
        self.calls += 1
        return np.array([[abs(w).mean(), 1 - abs(w).mean()] for w in windows])


def fake_analyze(audio, out, tick):
    if audio.name == "track_05.mp3":
        raise StageError("audio failed")
    out.write_text(json.dumps({"lyrics": [], "from": audio.read_text()}))


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """The example catalogue, with a fake audio file for every song."""
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))

    def fake_load(path):
        if not path.read_text():
            raise vibe.VibeError(f"cannot read {path.name}")
        return np.full(vibe.SR, float(path.read_text()), dtype=np.float32)

    monkeypatch.setattr(vibe, "load_audio", fake_load)
    folder = tmp_path / "storage" / "catalogue"
    folder.mkdir(parents=True)
    write(folder, example())
    for n, track in enumerate(example()["tracks"], 1):
        (folder / track["file"]).write_text(str(n / 10))
    return folder


def example():
    return copy.deepcopy(json.loads(EXAMPLE.read_text(encoding="utf-8")))


def write(folder, data):
    (folder / catalogue.FILE).write_text(json.dumps(data), encoding="utf-8")


def test_example_is_valid_and_can_show_a_blocked_track():
    tracks = catalogue.load(EXAMPLE).tracks
    licences = [licence for t in tracks for licence in t.licences if licence.exclusive]
    assert [(x.category, x.territories) for x in licences] == [("beer", ["RO"])]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"tier": "D"}, "track 2 (track_02): tier"),
        ({"writers": [{"name": "Ana", "share": 40}]}, "must add up to 100, not 90"),
        ({"writers": []}, "track 2 (track_02): writers"),
        ({"licence": []}, "track 2 (track_02): licence"),
        ({"file": "../secret.mp3"}, "inside the catalogue folder"),
        ({"file": "C:\\music\\a.mp3"}, "inside the catalogue folder"),
        ({"file": "track.txt"}, "file: must be one of"),
        ({"id": "a/b"}, "track 2 (a/b): id"),
        ({"id": "track_01"}, "id used twice: track_01"),
        ({"file": "track_01.mp3"}, "file used twice: track_01.mp3"),
        (
            {"licences": [{"category": "beer", "exclusive": True, "until": "soon"}]},
            "licences.0.until",
        ),
    ],
)
def test_bad_entries_are_named(folder, change, message):
    data = example()
    data["tracks"][1].update(change)
    write(folder, data)
    with pytest.raises(catalogue.CatalogueError) as e:
        catalogue.load(folder)
    assert message in str(e.value)


def test_every_bad_entry_is_reported_at_once(folder):
    data = example()
    del data["tracks"][0]["master"]
    data["tracks"][2] = "a song"
    write(folder, data)
    with pytest.raises(catalogue.CatalogueError) as e:
        catalogue.load(folder)
    assert "track 1 (track_01): master" in str(e.value)
    assert "track 3: " in str(e.value)


@pytest.mark.parametrize("text", ["", "{", "[]", "{}", '{"tracks": []}', '{"tracks": {}}'])
def test_broken_files_fail_clearly(folder, text):
    (folder / catalogue.FILE).write_text(text)
    with pytest.raises(catalogue.CatalogueError, match=r"catalogue\.json"):
        catalogue.load(folder)


def test_no_catalogue(tmp_path):
    with pytest.raises(catalogue.CatalogueError, match="no catalogue at"):
        catalogue.load(tmp_path / "nowhere")


def test_index_holds_only_the_catalogue(folder, capsys):
    (folder / "other.mp3").write_text("0.9")  # not in catalogue.json
    analyze = lambda audio, out, tick: out.write_text("{}")  # noqa: E731
    assert catalogue.main(["index"], FakeEmbedder, analyze) == 0
    assert json.loads(capsys.readouterr().out)["indexed"] == 5
    index = vibe.Index.load(catalogue.index_path())
    loaded = catalogue.load()
    assert index.paths == [str(loaded.audio(t)) for t in loaded.tracks]


def test_unchanged_songs_are_not_embedded_again(folder):
    catalogue.build_index(catalogue.load(), FakeEmbedder())
    (folder / "track_03.mp3").write_text("0.77")
    emb = FakeEmbedder()
    catalogue.build_index(catalogue.load(), emb)
    assert emb.calls == 1


def test_missing_and_unreadable_audio_is_reported(folder, capsys):
    (folder / "track_01.mp3").unlink()
    (folder / "track_02.mp3").write_text("")
    assert catalogue.main(["check"]) == 1
    assert json.loads(capsys.readouterr().out)["errors"] == ["missing audio: track_01.mp3"]
    assert catalogue.main(["index"], FakeEmbedder, fake_analyze) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["indexed"] == 3
    assert out["errors"] == [
        "missing audio: track_01.mp3",
        "cannot read track_02.mp3",
        "cannot analyse track_05.mp3: audio failed",
    ]


def test_no_audio_at_all(folder, capsys):
    for path in folder.glob("*.mp3"):
        path.unlink()
    assert catalogue.main(["index"], FakeEmbedder, fake_analyze) == 1
    assert "none of the audio files" in capsys.readouterr().err


def test_output_is_ascii(folder, capsys):
    """A Windows console cannot print every letter of a file name."""
    data = example()
    data["tracks"][0]["file"] = "piesă_țară.mp3"
    write(folder, data)
    assert catalogue.main(["check"]) == 1
    assert capsys.readouterr().out.isascii()


def test_songs_are_analysed_once(folder):
    songs = catalogue.load()
    assert catalogue.analysis(songs, songs.tracks[0]) is None
    assert catalogue.analyse(songs, fake_analyze) == ["cannot analyse track_05.mp3: audio failed"]
    assert catalogue.analysis(songs, songs.tracks[0])["from"] == "0.1"
    assert catalogue.analysis(songs, songs.tracks[4]) is None

    (folder / "track_02.mp3").write_text("0.55")
    assert catalogue.analysis(songs, songs.tracks[1]) is None  # about the old recording
    seen = []
    catalogue.analyse(songs, lambda audio, out, tick: seen.append(audio.name))
    assert seen == ["track_02.mp3", "track_05.mp3"]
