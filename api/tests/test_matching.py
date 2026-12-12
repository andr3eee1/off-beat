"""Ranking with the example catalogue and a fake embedder."""

import json
from datetime import date
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from offbeat_api import brief as briefs
from offbeat_api import catalogue as catalogues
from offbeat_api import matching, mock, vibe

EXAMPLE = Path(__file__).resolve().parents[1] / "catalogue.example.json"
SCHEMA = json.loads(
    (mock.REPO_ROOT / "contracts" / "brand_match.schema.json").read_text(encoding="utf-8")
)
RESULT = SCHEMA["properties"]["results"]["items"]["properties"]
TODAY = date(2026, 12, 13)
TEXT = (
    "30s TV + online spot for a beer brand, friends at the beach at sunset, upbeat, not EDM, "
    "female vocal, nothing about alcohol or drugs in the lyrics, Romania + Moldova, 6 months"
)
CLEAN = {"lyrics": [{"start": 10.0, "end": 14.0, "text": "Salt on my shoulders"}]}
DRINKS = {"lyrics": [*CLEAN["lyrics"], {"start": 40.0, "end": 44.0, "text": "pour me some wine"}]}


def brief(**changes):
    return {**briefs.read_with_rules(TEXT, 30), **changes}


def songs(**changes):
    """The example catalogue, with the first song changed."""
    example = catalogues.load(EXAMPLE)
    first = {**example.tracks[0].model_dump(), **changes}
    tracks = [catalogues.Track.model_validate(first), *example.tracks[1:]]
    return catalogues.Catalogue(example.folder, tracks)


def rank(parsed, catalogue=None, vibes=None, analyses=None, today=TODAY):
    catalogue = catalogue or songs()
    if analyses is None:
        analyses = {t.id: CLEAN for t in catalogue.tracks}
    results = matching.rank(parsed, catalogue, vibes or {}, analyses, today)
    for n, result in enumerate(results, 1):
        assert result["rank"] == n
        for field, value in result.items():
            jsonschema.validate(value, RESULT[field])
    blocked = [matching.is_blocked(r) for r in results]
    assert blocked == sorted(blocked)  # never above a clean one
    return {r["track_id"]: r for r in results}


def first_flags(parsed, analyses=None, today=TODAY, **changes):
    return rank(parsed, songs(**changes), analyses=analyses, today=today)["track_01"]["flags"]


def licence(**changes):
    base = {"category": "beer", "exclusive": True, "until": "2027-06-30", "territories": ["RO"]}
    return [{**base, **changes}]


def test_example_brief():
    results = rank(brief(), analyses={"track_01": CLEAN, "track_02": CLEAN, "track_05": DRINKS})
    assert list(results)[0] == "track_01"
    assert results["track_04"]["flags"] == [
        {
            "kind": "licence",
            "severity": "block",
            "detail": "Exclusive licence for beer in Romania until 2027-06-30.",
        },
        {
            "kind": "lyrics",
            "severity": "warn",
            "detail": "The lyrics could not be checked: listen before using it.",
        },
    ]
    [lyrics] = results["track_05"]["flags"]
    assert (lyrics["kind"], lyrics["severity"]) == ("lyrics", "block")
    assert 40 <= lyrics["at_sec"] <= 44
    assert lyrics["detail"] == 'Mentions alcohol: "pour me some wine".'
    assert "genre" in {f["kind"] for f in results["track_03"]["flags"]}
    assert "Female vocals, as asked." in results["track_01"]["reasons"]
    checked = "No alcohol or drugs found in the lyrics (Romanian and English words checked)."
    assert checked in results["track_01"]["reasons"]


@pytest.mark.parametrize(
    ("change", "wanted", "severity"),
    [
        ({}, {}, "block"),
        ({"territories": ["WW"]}, {}, "block"),
        ({"territories": ["FR"]}, {"territories": ["WW"]}, "block"),
        ({"territories": ["FR"]}, {}, None),
        ({"until": "2026-12-13"}, {}, "block"),  # still runs on its last day
        ({"until": "2026-12-12"}, {}, None),
        ({"category": "banking"}, {}, None),
        ({"exclusive": False}, {}, None),
        ({"exclusive": False}, {"exclusive": True}, "block"),
        ({"category": "banking"}, {"exclusive": True}, "warn"),
        ({}, {"category": None}, "warn"),
    ],
)
def test_licence_clash(change, wanted, severity):
    flags = first_flags(brief(**wanted), licences=licence(**change))
    assert [f["severity"] for f in flags if f["kind"] == "licence"] == [severity] * bool(severity)


@pytest.mark.parametrize(
    ("genres", "excluded", "severity"),
    [
        (["techno"], ["edm"], "block"),
        (["indie pop"], ["edm"], None),
        (["electronic"], ["edm"], "warn"),
        (["house"], ["electronic"], "block"),
        (["indie pop"], ["pop"], "warn"),
        (["trap"], ["rap"], None),
        (["pop", "rap"], ["rap"], "block"),
        (["edm"], [], None),
    ],
)
def test_genres(genres, excluded, severity):
    flags = first_flags(brief(genres_excluded=excluded), genres=genres)
    assert [f["severity"] for f in flags if f["kind"] == "genre"] == [severity] * bool(severity)


def test_lyrics_not_checked_is_said():
    for analysis in (None, {"lyrics": []}):
        [flag] = first_flags(brief(), analyses={"track_01": analysis})
        assert (flag["kind"], flag["severity"]) == ("lyrics", "warn")
    assert first_flags(brief(), analyses={}, vocals="instrumental") == []
    assert first_flags(brief(lyric_exclusions=[]), analyses={}) == []


def test_own_words_are_looked_for():
    flags = first_flags(brief(lyric_exclusions=["shoulders"]))
    assert flags[0]["detail"] == 'Mentions "shoulders": "Salt on my shoulders".'


def test_vibe_vocals_and_energy_decide_the_order():
    plain = brief(genres_excluded=[], lyric_exclusions=[], category="fashion")
    assert list(rank(plain, vibes={"track_03": 1.0, "track_01": 0.2}))[0] == "track_03"
    calm = rank(brief(energy="low", category="fashion"))
    assert "More energy than the brief asks for." in calm["track_01"]["reasons"]
    male = rank(brief(vocals="male", category="fashion"))
    assert list(male)[0] == "track_04"  # mixed vocals, the others are female
    assert "Female vocals, while the brief asks for a male vocal." in male["track_01"]["reasons"]


def test_long_catalogue_is_cut():
    example = catalogues.load(EXAMPLE)
    tracks = [t.model_copy(update={"id": f"{t.id}_{n}"}) for n in range(6) for t in example.tracks]
    results = rank(brief(), catalogues.Catalogue(example.folder, tracks))
    assert sum(not matching.is_blocked(r) for r in results.values()) == matching.MAX_FITS
    assert sum(matching.is_blocked(r) for r in results.values()) == matching.MAX_BLOCKED


class FakeEmbedder:
    name = "fake"

    def text(self, text):
        return np.array([1.0, 0.0])


def save_index(monkeypatch, tmp_path, catalogue, vectors):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    paths = [str(catalogue.audio(t)) for t in catalogue.tracks][: len(vectors)]
    vibe.Index("fake", paths, [""] * len(paths), np.array(vectors)).save(catalogues.index_path())


def test_vibe_scores_go_from_0_to_1(monkeypatch, tmp_path):
    catalogue = songs()
    save_index(monkeypatch, tmp_path, catalogue, [[0.1, 0.9], [0.9, 0.1], [0.5, 0.5]])
    scores = matching.vibe_scores(catalogue, brief(), lambda name: FakeEmbedder())
    assert (scores["track_01"], scores["track_02"]) == (0, 1)
    assert 0 < scores["track_03"] < 1
    assert "track_04" not in scores


def test_ranking_goes_on_without_the_vibe_search(monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    assert len(matching.match(brief(), songs())) == 5

    def no_torch(name):
        raise vibe.VibeError("needs its extra")

    save_index(monkeypatch, tmp_path, songs(), [[1.0, 0.0]])
    assert len(matching.match(brief(), songs(), no_torch)) == 5


def test_vibe_query():
    text = matching.vibe_query(brief(moods=["upbeat", "beach"]))
    assert text == "upbeat, beach music with high energy, female vocals"
    assert matching.vibe_query(brief(moods=[], energy="medium", vocals="any")) == "music"


def test_command_line_without_a_catalogue(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(matching.copywriting, "load_env", lambda: None)
    assert matching.main(["upbeat"]) == 1
    assert "no catalogue at" in capsys.readouterr().err
