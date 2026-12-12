import json

import jsonschema
import pytest
from fastapi.testclient import TestClient
from offbeat_api import main, mock

CONTRACTS = mock.REPO_ROOT / "contracts"
SCHEMA = json.loads((CONTRACTS / "brand_match.schema.json").read_text(encoding="utf-8"))
MOCK = json.loads((CONTRACTS / "mocks" / "brand_match.mock.json").read_text(encoding="utf-8"))
BRIEF = {"brief": "friends at the beach", "length": "15"}
AD = {"ad_video": ("ad.mp4", b"ad", "video/mp4")}


@pytest.fixture
def clock(monkeypatch):
    time = {"t": 0.0}
    monkeypatch.setattr(mock, "now", lambda: time["t"])
    return time


@pytest.fixture
def client(monkeypatch, tmp_path, clock):
    monkeypatch.setenv("OFFBEAT_PIPELINE", "mock")
    monkeypatch.setenv("MOCK_CLIPS_DIR", str(tmp_path))
    (tmp_path / "a.mp4").write_bytes(b"video")
    return TestClient(main.app)


def walk(client, clock, files=None):
    """Every answer of a match, polled until it is done."""
    res = client.post("/brand/matches", data=BRIEF, files=files)
    assert res.status_code == 202
    match_id = res.json()["match_id"]
    answers = []
    while not answers or answers[-1]["status"] != "done":
        answers.append(client.get(f"/brand/matches/{match_id}").json())
        jsonschema.validate(answers[-1], SCHEMA)
        assert answers[-1]["match_id"] == match_id
        clock["t"] += 0.5
        assert clock["t"] < 60
    return answers


def test_match_with_an_ad_walks_through_every_status(client, clock):
    answers = walk(client, clock, AD)
    statuses = list(dict.fromkeys(a["status"] for a in answers))
    assert [*statuses, "failed"] == SCHEMA["properties"]["status"]["enum"]
    progress = [a["progress"] for a in answers]
    assert progress == sorted(progress) and progress[-1] == 100
    assert answers[0]["parsed_brief"] is None
    assert all(a["results"] == [] for a in answers[:-1])
    assert answers[-1]["parsed_brief"]["length"] == 15


def test_match_without_an_ad_has_no_synced_video(client, clock):
    answers = walk(client, clock)
    assert "syncing" not in {a["status"] for a in answers}
    assert all(t["synced_video_url"] is None for t in answers[-1]["results"])


def test_every_url_in_a_result_plays(client, clock):
    result = walk(client, clock, AD)[-1]
    cuts = [url for t in result["results"] for url in t["cuts"].values()]
    videos = [t["synced_video_url"] for t in result["results"] if t["synced_video_url"]]
    assert len(cuts) == 9 and videos
    for url, kind in [*((u, "audio/wav") for u in cuts), *((u, "video/mp4") for u in videos)]:
        res = client.get(url, headers={"Range": "bytes=0-3"})
        assert res.status_code == 206
        assert res.headers["content-type"] == kind


@pytest.mark.parametrize(
    ("data", "files"),
    [
        ({"length": "30"}, None),
        ({"brief": "  ", "length": "30"}, None),
        ({"brief": "x" * 2001, "length": "30"}, None),
        ({"brief": "beach"}, None),
        ({"brief": "beach", "length": "20"}, None),
        (BRIEF, {"ad_video": ("ad.gif", b"x", "image/gif")}),
    ],
)
def test_bad_requests_are_422(client, data, files):
    res = client.post("/brand/matches", data=data, files=files)
    assert res.status_code == 422
    assert isinstance(res.json()["detail"], str)


@pytest.mark.parametrize(
    "path",
    ["nope", "match_mock_001/tracks/track_04/cuts/30", "match_mock_001/tracks/track_02/video"],
)
def test_missing_things_are_404(client, path):
    assert client.get(f"/brand/matches/{path}").status_code == 404


def test_contract_mock_is_always_there(client):
    assert client.get("/brand/matches/match_mock_001").json() == MOCK


def test_mock_quotes_add_up():
    for track in MOCK["results"]:
        if quote := track["quote"]:
            fee = 1.0
            for factor in quote["breakdown"].values():
                fee *= factor
            assert round(fee) == quote["fee_eur"]
            assert sum(s["percent"] for s in quote["splits"]) == 100
            assert sum(s["amount_eur"] for s in quote["splits"]) == pytest.approx(quote["fee_eur"])


def test_schema_keeps_blocked_tracks_apart():
    bad = json.loads(json.dumps(MOCK))
    bad["results"][0]["flags"] = [{"kind": "genre", "severity": "block", "detail": "EDM"}]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, SCHEMA)


def test_real_mode_says_not_ready(client, monkeypatch):
    monkeypatch.setenv("OFFBEAT_PIPELINE", "real")
    assert client.post("/brand/matches", data=BRIEF).status_code == 501
