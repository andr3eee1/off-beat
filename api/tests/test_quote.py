import itertools
import json
from pathlib import Path

import jsonschema
import pytest
from offbeat_api import brief as briefs
from offbeat_api import catalogue as catalogues
from offbeat_api import mock, quote

EXAMPLE = Path(__file__).resolve().parents[1] / "catalogue.example.json"
CONTRACTS = mock.REPO_ROOT / "contracts"
SCHEMA = json.loads((CONTRACTS / "brand_match.schema.json").read_text(encoding="utf-8"))
QUOTE = SCHEMA["properties"]["results"]["items"]["properties"]["quote"]
MOCK = json.loads((CONTRACTS / "mocks" / "brand_match.mock.json").read_text(encoding="utf-8"))
TRACKS = {t.id: t for t in catalogues.load(EXAMPLE).tracks}


def price(track="track_01", **changes):
    track = TRACKS[track] if isinstance(track, str) else track
    result = quote.quote(track, {**MOCK["parsed_brief"], **changes})
    jsonschema.validate(result, QUOTE)
    return result


def publishing(writers, publishers=()):
    def shares(values):
        return [catalogues.Share(name=f"P{n}", share=v) for n, v in enumerate(values)]

    update = {"writers": shares(writers), "publishers": shares(publishers)}
    return TRACKS["track_01"].model_copy(update=update)


@pytest.mark.parametrize("track", ["track_01", "track_02", "track_03"])
def test_example_brief_gives_the_quotes_in_the_contract_mock(track):
    """A, B and C tier; the mock's numbers are what web builds on."""
    [expected] = [t["quote"] for t in MOCK["results"] if t["track_id"] == track]
    assert price(track) == expected


def test_exclusive_deal_costs_more():
    result = price(exclusive=True)
    assert result["breakdown"]["exclusive"] == 1.4
    assert result["fee_eur"] == 6048  # 4320 x 1.4


@pytest.mark.parametrize(
    ("change", "field", "factor"),
    [
        ({"territories": ["RO"]}, "territory", 1),
        ({"territories": ["RO", "RO", "NO"]}, "territory", 1.5),
        ({"territories": ["WW"]}, "territory", 25),
        ({"territories": [*briefs.EU, "US", "GB", "JP", "CA"]}, "territory", 25),
        ({"media": ["tv", "online", "social", "radio", "cinema"]}, "media", 2.9),
        ({"months": 1}, "term", 0.3),
        ({"months": 2}, "term", 0.5),
        ({"months": 12}, "term", 1),
        ({"months": 13}, "term", 1.6),
        ({"months": 37}, "term", 2.6),
        ({"months": 120}, "term", 5.6),
        ({"length": 6}, "length", 0.6),
    ],
)
def test_factors(change, field, factor):
    assert price(**change)["breakdown"][field] == factor


def test_more_countries_never_cost_less():
    eu = price(territories=briefs.EU)["fee_eur"]
    assert price(territories=["DE", "FR"])["fee_eur"] < eu < price(territories=["WW"])["fee_eur"]


@pytest.mark.parametrize(
    "track",
    [
        publishing([100]),
        publishing([33.33, 33.33, 33.34]),
        publishing([33.333, 33.333, 33.333]),
        publishing([0.1, 12.5], [43.7, 43.7]),
        publishing([100 / 7] * 7),
    ],
)
def test_splits_always_add_up(track):
    for territories, media, months, length, exclusive in itertools.product(
        (["MD"], ["RO", "MD"], ["NO", "DE"]),
        (["radio"], ["tv", "social"]),
        (1, 6, 40),
        (30, 6),
        (0, 1),
    ):
        result = price(
            track,
            territories=territories,
            media=media,
            months=months,
            length=length,
            exclusive=bool(exclusive),
        )
        parts = result["splits"]
        assert sum(round(p["percent"] * 100) for p in parts) == 100 * 100
        assert sum(round(p["amount_eur"] * 100) for p in parts) == result["fee_eur"] * 100
        assert parts[0]["percent"] == 50 and parts[0]["role"] == "master"


def test_licence_draft():
    parsed = MOCK["parsed_brief"]
    text = quote.licence_text(TRACKS["track_01"], parsed, price())
    assert text.startswith("DRAFT - not legal advice")
    for part in [
        '"Salt on My Shoulders" by Mara Vale',
        "Licensors: Blue Pier Records, Mara Vale, Ilie Dorin, Blue Pier Publishing",
        "Licensee: [brand name] (beer)",
        "Media: TV, online",
        "Territories: Romania, Moldova",
        "Term: 6 months",
        "Length: 30 seconds",
        "Exclusive: no",
        "Fee: EUR 4,320",
        "- Mara Vale (writer): 20% = EUR 864.00",
    ]:
        assert part in text


def test_licence_draft_without_a_category():
    parsed = {**MOCK["parsed_brief"], "category": None, "months": 1, "exclusive": True}
    text = quote.licence_text(TRACKS["track_03"], parsed, price("track_03"))
    assert "Licensee: [brand name]\n" in text
    assert "Term: 1 month from" in text and "Exclusive: yes" in text
    assert "Licensors: Sora Lind\n" in text


def test_territory_names():
    assert briefs.territory_names(["GB", "US", "ZZ"]) == "United Kingdom, United States, ZZ"
    assert briefs.territory_names(["WW"]) == "worldwide"
    assert briefs.territory_names([*briefs.EU, "MD"]) == "European Union, Moldova"
    assert all(briefs.territory_names([c]).replace(" ", "").isalpha() for c in briefs.COUNTRIES)


def test_command_line(capsys, monkeypatch):
    monkeypatch.setattr(quote.copywriting, "load_env", lambda: None)
    args = ["TV spot for a bank, 12 months", "--catalogue", str(EXAMPLE)]
    assert quote.main(["track_03", *args]) == 0
    out = capsys.readouterr().out
    assert '"fee_eur": 800' in out and "SYNCHRONISATION LICENCE" in out
    assert quote.main(["nope", *args]) == 1
    assert "there are: track_01" in capsys.readouterr().err
