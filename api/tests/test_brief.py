"""Briefs read by the rules and by a fake Gemini client."""

import json

import jsonschema
import pytest
from offbeat_api import brief, mock

SCHEMA = json.loads(
    (mock.REPO_ROOT / "contracts" / "brand_match.schema.json").read_text(encoding="utf-8")
)["properties"]["parsed_brief"]
EXAMPLE = (
    "30s TV + online spot for a beer brand, friends at the beach at sunset, upbeat, not EDM, "
    "female vocal, nothing about alcohol or drugs in the lyrics, Romania + Moldova, 6 months"
)
EXPECTED = {
    "energy": "high",
    "vocals": "female",
    "genres_excluded": ["edm"],
    "lyric_exclusions": ["alcohol", "drugs"],
    "category": "beer",
    "territories": ["RO", "MD"],
    "media": ["tv", "online"],
    "months": 6,
    "exclusive": False,
    "length": 30,
}


class FakeClient:
    def __init__(self, answer=None, error=None):
        self.answer = answer
        self.error = error
        self.bodies = []

    def generate(self, model, body):
        self.bodies.append(body)
        if self.error:
            raise self.error
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
        return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}


def rules(text, length=30):
    result = brief.read_with_rules(text, length)
    jsonschema.validate(result, SCHEMA)
    return result


def with_llm(answer, text=EXAMPLE, length=30):
    result = brief.parse_brief(text, length, FakeClient(answer))
    jsonschema.validate(result, SCHEMA)
    return result


def test_rules_read_the_example():
    result = rules(EXAMPLE)
    assert {k: v for k, v in result.items() if k != "moods"} == EXPECTED
    assert result["moods"] == ["friends", "beach", "sunset", "upbeat"]


def test_rules_read_romanian():
    result = rules(
        "Spot TV pentru o marcă de bere, prieteni la plajă, vesel, fără manele sau trap, "
        "voce feminină, fără droguri în versuri, România și Republica Moldova, 3 luni"
    )
    assert result["genres_excluded"] == ["manele", "trap"]
    assert result["lyric_exclusions"] == ["drugs"]
    assert (result["vocals"], result["category"], result["months"]) == ("female", "beer", 3)
    assert result["territories"] == ["RO", "MD"]


def test_rules_read_the_other_briefs_on_the_web_page():
    shoes = rules(
        "15s Instagram and TikTok ad for a running shoe launch, city streets at night, high "
        "energy, hip hop or drill welcome, no explicit lyrics, worldwide online, 3 months"
    )
    assert shoes["genres_excluded"] == []
    assert shoes["lyric_exclusions"] == ["explicit"]
    assert (shoes["energy"], shoes["vocals"], shoes["months"]) == ("high", "any", 3)
    assert shoes["territories"] == ["WW"] and shoes["media"] == ["online", "social"]

    bank = rules(
        "6s YouTube bumper for a mobile banking app, calm and confident, instrumental only, "
        "nothing sad, Romania, 12 months"
    )
    assert bank["moods"] == ["calm", "confident"]
    assert (bank["energy"], bank["vocals"], bank["category"]) == ("low", "instrumental", "banking")

    festival = rules("film for a summer music festival, electronic is fine, EU, 2 months")
    assert len(festival["territories"]) == 27 and "RO" in festival["territories"]
    assert festival["genres_excluded"] == []


@pytest.mark.parametrize(
    ("text", "field", "value"),
    [
        ("no EDM, techno or trap, pop", "genres_excluded", ["edm", "techno", "trap"]),
        ("not EDM, pop", "genres_excluded", ["edm"]),
        ("not EDM but pop is great", "genres_excluded", ["edm"]),
        ("no alcohol, drugs or swearing", "lyric_exclusions", ["alcohol", "drugs", "explicit"]),
        ("nothing about war or politics in the lyrics", "lyric_exclusions", ["war", "politics"]),
        ("fără țuică în versuri", "lyric_exclusions", ["tuica"]),
        ("no guns or war in the lyrics", "lyric_exclusions", ["guns", "war"]),
        ("lyrics should not mention drinking", "lyric_exclusions", ["alcohol"]),
        ("no EDM, TV in Romania", "lyric_exclusions", []),
        ("no lyrics about war", "vocals", "any"),
        ("fără versuri explicite", "vocals", "any"),
        ("fără versuri", "vocals", "instrumental"),
        ("no voice over", "vocals", "any"),
        ("women's shoes", "vocals", "any"),
        ("male or female vocal", "vocals", "any"),
        ("male vocals", "vocals", "male"),
        ("no TV, only radio", "media", ["radio"]),
        ("not only TV but also cinema", "media", ["tv", "cinema"]),
        ("RO + MD", "territories", ["RO", "MD"]),
        ("IT IS FOR US ALL", "territories", ["RO"]),
        ("UK and Germany", "territories", ["GB", "DE"]),
        ("UK + US", "territories", ["GB", "US"]),
        ("tell us more", "territories", ["RO"]),
        ("8 weeks", "months", 2),
        ("two years", "months", 24),
        ("half a year", "months", 6),
        ("celebrating 20 years", "months", 12),
        ("exclusive rights", "exclusive", True),
        ("non-exclusive", "exclusive", False),
        ("fără exclusivitate", "exclusive", False),
        ("an exclusive beach club", "exclusive", False),
        ("not too slow, happy", "energy", "high"),
        ("an ad for a new dating app", "category", "dating"),
        ("nothing about beer", "category", None),
    ],
)
def test_rules_details(text, field, value):
    assert rules(text)[field] == value


@pytest.mark.parametrize("text", ["", "?", "ad", "x" * 2000, "not " * 500, "🎵 🎶"])
def test_rules_never_fail(text):
    result = rules(text, 6)
    assert result["length"] == 6 and result["territories"] == ["RO"]


def test_no_key_uses_the_rules(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert brief.parse_brief(EXAMPLE, 15) == rules(EXAMPLE, 15)


@pytest.mark.parametrize("client", [FakeClient(error=RuntimeError("busy")), FakeClient("oops")])
def test_failed_call_uses_the_rules(client):
    assert brief.parse_brief(EXAMPLE, 30, client) == rules(EXAMPLE)


def test_llm_answer_is_used():
    client = FakeClient({"moods": ["Carefree", "golden hour"], "months": 7, "exclusive": True})
    result = brief.parse_brief(EXAMPLE, 30, client)
    assert result["moods"] == ["carefree", "golden hour"]
    assert (result["months"], result["exclusive"]) == (7, True)
    assert result["category"] == "beer"  # left out, so from the rules
    body = client.bodies[0]
    assert EXAMPLE in body["contents"][0]["parts"][0]["text"]
    assert body["generationConfig"]["responseJsonSchema"] == brief.ANSWER_SCHEMA


def test_wrong_llm_values_are_replaced_by_the_rules():
    wrong = {
        "moods": "happy",
        "energy": "extreme",
        "vocals": None,
        "genres_excluded": [1, None],
        "lyric_exclusions": None,
        "category": "",
        "territories": ["Romania", 3],
        "media": ["billboard"],
        "months": 0,
        "exclusive": "no",
        "length": 99,
        "extra": 1,
    }
    result = with_llm(wrong)
    assert result == {**rules(EXAMPLE), "genres_excluded": []}


def test_llm_cannot_drop_a_lyric_exclusion():
    result = with_llm({"lyric_exclusions": ["alcoholic drinks", "Violence"]})
    assert result["lyric_exclusions"] == ["alcohol", "drugs", "violence"]


def test_llm_words_match_the_catalogue():
    result = with_llm({"category": "Craft beer", "territories": ["uk", "eu", "FR"]})
    assert result["category"] == "beer"
    assert result["territories"][0] == "GB" and len(result["territories"]) == 28
    assert with_llm({"territories": ["RO", "WW"]})["territories"] == ["WW"]
    assert with_llm({"category": "Pet care"})["category"] == "pet care"


def test_command_line(capsys, monkeypatch):
    monkeypatch.setattr(brief.copywriting, "load_env", lambda: None)
    assert brief.main(["spot for a bank", "--length", "6", "--rules"]) == 0
    assert json.loads(capsys.readouterr().out)["category"] == "banking"
