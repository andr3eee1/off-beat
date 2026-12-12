"""Real SyncScout matches, with fake render tools and without the vibe model."""

import json
import shutil
import threading
import time
from pathlib import Path

import jsonschema
import pytest
from fastapi.testclient import TestClient
from offbeat_api import brand, main, mock
from offbeat_api import catalogue as catalogues

EXAMPLE = Path(__file__).resolve().parents[1] / "catalogue.example.json"
SCHEMA = json.loads(
    (mock.REPO_ROOT / "contracts" / "brand_match.schema.json").read_text(encoding="utf-8")
)
BEER = {
    "brief": "spot for a beer brand, upbeat, female vocal, nothing about alcohol, Romania",
    "length": "15",
}
AD = {"ad_video": ("ad.mov", b"the ad", "video/quicktime")}


class Render:
    """Stands in for the render area's commands."""

    def __init__(self):
        self.calls = []
        self.fail = lambda name, args: False
        self.hang = None
        self.reached = threading.Event()

    def __call__(self, name, args, log_file):
        self.calls.append((name, args))
        if self.hang:
            self.reached.set()
            self.hang.wait(20)
        if self.fail(name, args):
            raise RuntimeError("ffmpeg said C:\\secret\\path")
        out = Path(args[args.index("-o") + 1])
        if name == "adsync":
            out.write_bytes(b"synced")
        else:
            for n in json.loads(Path(args[1]).read_text()):
                (out / f"cut_{n}s.mp3").write_bytes(f"cut {n}".encode())


@pytest.fixture
def render(monkeypatch):
    render = Render()
    monkeypatch.setattr(brand, "render_tool", render)
    return render


@pytest.fixture
def storage(monkeypatch, tmp_path):
    """Storage with the example catalogue and a file for every song."""
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    monkeypatch.delenv("OFFBEAT_PIPELINE", raising=False)
    folder = tmp_path / "catalogue"
    folder.mkdir()
    shutil.copy(EXAMPLE, folder / catalogues.FILE)
    for track in catalogues.load(folder).tracks:
        (folder / track.file).write_bytes(b"song")
    return tmp_path


def start_server(monkeypatch):
    monkeypatch.setattr(main, "_matches", None)
    return TestClient(main.app)


@pytest.fixture
def client(monkeypatch, storage, render):
    return start_server(monkeypatch)


def send(client, data=BEER, files=None):
    res = client.post("/brand/matches", data=data, files=files)
    assert res.status_code == 202
    return res.json()["match_id"]


def wait(client, match_id):
    until = time.monotonic() + 20
    last = 0
    while time.monotonic() < until:
        answer = client.get(f"/brand/matches/{match_id}").json()
        jsonschema.validate(answer, SCHEMA)
        assert answer["progress"] >= last
        last = answer["progress"]
        if answer["status"] in ("done", "failed"):
            return answer
        time.sleep(0.02)
    raise AssertionError("the match never ended")


def test_match_with_an_ad(client, render):
    answer = wait(client, send(client, files=AD))
    assert (answer["status"], answer["progress"], answer["error"]) == ("done", 100, None)
    assert answer["parsed_brief"]["category"] == "beer"
    fits = [r for r in answer["results"] if r["quote"]]
    assert len(fits) == 4
    [blocked] = [r for r in answer["results"] if not r["quote"]]
    assert (blocked["track_id"], blocked["rank"], blocked["cuts"]) == ("track_04", 5, {})
    assert not any("track_04" in str(args) for _, args in render.calls)

    for result in fits:
        for length, url in result["cuts"].items():
            res = client.get(url, headers={"Range": "bytes=0-2"})
            assert (res.status_code, res.headers["content-type"]) == (206, "audio/mpeg")
            assert client.get(url).content == f"cut {length}".encode()
        res = client.get(result["synced_video_url"])
        assert (res.content, res.headers["content-type"]) == (b"synced", "video/mp4")


def test_ad_gets_the_length_the_brand_asked_for(client, render):
    wait(client, send(client, files=AD))
    args = next(args for name, args in render.calls if name == "adsync")
    assert Path(args[2]).read_bytes() == b"the ad"
    assert float(args[args.index("--end") + 1]) - float(args[args.index("--start") + 1]) == 15


def test_match_without_an_ad(client, render):
    answer = wait(client, send(client))
    assert answer["status"] == "done"
    assert all(r["synced_video_url"] is None for r in answer["results"])
    assert {name for name, _ in render.calls} == {"adcuts"}


def test_song_that_cannot_be_cut_is_left_out(client, render):
    render.fail = lambda name, args: "track_01" in args[0]
    answer = wait(client, send(client))
    assert [r["rank"] for r in answer["results"]] == [1, 2, 3, 4]
    assert "track_01" not in {r["track_id"] for r in answer["results"]}


def test_song_without_audio_is_left_out(client, storage):
    (storage / "catalogue" / "track_02.mp3").unlink()
    answer = wait(client, send(client))
    assert "track_02" not in {r["track_id"] for r in answer["results"]}


def test_one_failed_sync_only_loses_that_video(client, render):
    render.fail = lambda name, args: name == "adsync" and "track_01" in args[1]
    answer = wait(client, send(client, files=AD))
    videos = {r["track_id"]: r["synced_video_url"] for r in answer["results"] if r["quote"]}
    assert videos.pop("track_01") is None and all(videos.values())


@pytest.mark.parametrize(
    ("tool", "words"), [("adcuts", "could not be cut"), ("adsync", "ad video")]
)
def test_failed_step_has_a_clear_message(client, render, tool, words):
    render.fail = lambda name, args: name == tool
    answer = wait(client, send(client, files=AD))
    assert answer["status"] == "failed" and answer["results"] == []
    assert words in answer["error"] and "secret" not in answer["error"]
    # and the next one works
    render.fail = lambda name, args: False
    assert wait(client, send(client))["status"] == "done"


def test_unexpected_failure_keeps_its_details_in_the_log(client, monkeypatch):
    def broken(*args):
        raise KeyError("internal")

    monkeypatch.setattr(brand.matching, "match", broken)
    answer = wait(client, send(client))
    assert answer["status"] == "failed" and "internal" not in answer["error"]


def test_no_catalogue_is_said(client, storage):
    (storage / "catalogue" / catalogues.FILE).unlink()
    answer = wait(client, send(client))
    assert answer["error"] == "The song catalogue is not set up on this server."


def test_not_found(client):
    match_id = send(client)
    wait(client, match_id)
    base = f"/brand/matches/{match_id}/tracks"
    for path in (
        "/brand/matches/nope",
        f"{base}/track_01/video",
        f"{base}/track_01/cuts/20",
        f"{base}/track_04/cuts/30",
        f"{base}/..%2F..%2Fx/cuts/30",
        "/brand/matches/match_mock_001",
    ):
        assert client.get(path).status_code == 404


def test_ad_video_size_is_checked(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_AD_MB", 0)
    assert client.post("/brand/matches", data=BEER, files=AD).status_code == 422


def test_finished_match_survives_a_restart(client, monkeypatch):
    match_id = send(client, files=AD)
    before = wait(client, match_id)
    again = start_server(monkeypatch)
    assert again.get(f"/brand/matches/{match_id}").json() == before
    assert again.get(before["results"][0]["cuts"]["6"]).content == b"cut 6"


def test_interrupted_match_starts_over_when_asked_for(client, monkeypatch, render):
    render.hang = threading.Event()
    match_id = send(client, files=AD)
    assert render.reached.wait(10)
    main._matches.save = lambda match: None  # the old server is gone
    old, render.hang = render.hang, None
    try:
        again = start_server(monkeypatch)
        answer = wait(again, match_id)
        assert answer["status"] == "done"
        assert again.get(answer["results"][0]["synced_video_url"]).content == b"synced"
        assert main._matches.matches[match_id].attempt == 2
    finally:
        old.set()


def test_match_that_keeps_stopping_the_server_is_given_up(client, storage, monkeypatch):
    match_id = send(client)
    wait(client, match_id)
    path = storage / "matches" / match_id / "match.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**state, "status": "cutting", "attempt": brand.MAX_ATTEMPTS}))
    assert wait(start_server(monkeypatch), match_id)["status"] == "failed"


def test_broken_saved_match_is_skipped(storage, monkeypatch, render):
    (storage / "matches" / "match_x").mkdir(parents=True)
    (storage / "matches" / "match_x" / "match.json").write_text("{")
    client = start_server(monkeypatch)
    assert client.get("/brand/matches/match_x").status_code == 404


def test_segments_for_every_length():
    analysis = json.loads(
        (mock.REPO_ROOT / "contracts" / "mocks" / "audio_analysis.mock.json").read_text()
    )
    full = brand.ad_segments({**analysis, "downbeats": [n * 1.935 for n in range(94)]})
    assert all(not full[n]["short"] for n in ("30", "15", "6"))

    no_bars = brand.ad_segments({"duration_sec": 100.0, "hook": {"start": 90.0}, "downbeats": []})
    assert no_bars["30"] == {"start": 70.0, "end": 100.0, "short": False}
    assert no_bars["6"] == {"start": 90.0, "end": 96.0, "short": False}
    tiny = brand.ad_segments({"duration_sec": 10.0})
    assert tiny["15"] == {"start": 0.0, "end": 10.0, "short": True}
    assert brand.ad_segments(None)["6"] == {"start": 0.0, "end": 6.0, "short": False}


def test_short_song_says_so(client, monkeypatch):
    monkeypatch.setattr(brand.catalogues, "analysis", lambda *_: {"duration_sec": 10.0})
    answer = wait(client, send(client))
    assert "The song is too short for a full 15 s cut." in answer["results"][0]["reasons"]
