import io
import json
import zipfile
from pathlib import Path

import jsonschema
import pytest
from fastapi.testclient import TestClient
from offbeat_api import main, mock

SCHEMA = json.loads(
    (mock.REPO_ROOT / "contracts" / "job_status.schema.json").read_text(encoding="utf-8")
)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(mock, "now", c)
    return c


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "store", mock.MockStore())
    monkeypatch.setenv("OFFBEAT_PIPELINE", "mock")
    monkeypatch.setenv("MOCK_CLIPS_DIR", str(tmp_path / "clips"))
    return TestClient(main.app)


@pytest.fixture
def samples(tmp_path) -> list[Path]:
    folder = tmp_path / "clips"
    folder.mkdir()
    files = []
    for i in range(3):
        p = folder / f"sample_{i}.mp4"
        p.write_bytes(bytes([i]) * 1000)
        files.append(p)
    return files


def upload(client, **overrides):
    files = overrides.pop(
        "files",
        [
            ("audio", ("track.mp3", b"ID3", "audio/mpeg")),
            ("media", ("a.jpg", b"\xff\xd8", "image/jpeg")),
            ("media", ("b.mp4", b"\x00", "video/mp4")),
        ],
    )
    data = overrides.pop("data", {"artist_name": "Nova", "track_title": "Late"})
    return client.post("/jobs", files=files, data=data)


def test_create_job_is_queued(client, clock):
    res = upload(client)
    assert res.status_code == 202
    body = res.json()
    jsonschema.validate(body, SCHEMA)
    assert body["status"] == "queued"
    assert body["progress"] == 0
    assert body["clips"] == []


@pytest.mark.parametrize(
    "files",
    [
        [("media", ("a.jpg", b"x", "image/jpeg"))],
        [("audio", ("track.mp3", b"x", "audio/mpeg"))],
        [("audio", ("track.ogg", b"x", "audio/ogg")), ("media", ("a.jpg", b"x", "image/jpeg"))],
        [("audio", ("track.mp3", b"x", "audio/mpeg")), ("media", ("a.gif", b"x", "image/gif"))],
    ],
)
def test_create_job_rejects_bad_uploads(client, clock, files):
    assert upload(client, files=files).status_code == 422


def test_job_walks_through_every_stage(client, clock):
    job_id = upload(client).json()["id"]
    seen = []
    last_progress = -1
    for t in [0, 1, 2, 4, 6, 10, 12, 13.9, 14, 60]:
        clock.t = 1000.0 + t
        body = client.get(f"/jobs/{job_id}").json()
        jsonschema.validate(body, SCHEMA)
        assert body["progress"] >= last_progress
        last_progress = body["progress"]
        if not seen or seen[-1] != body["status"]:
            seen.append(body["status"])
    assert seen == ["queued", "analyzing", "rendering", "generating_copy", "done"]

    assert body["progress"] == 100
    assert len(body["clips"]) == 10
    assert {c["template"] for c in body["clips"]} == set(mock.TEMPLATES)
    assert body["export_zip_url"] == f"/jobs/{job_id}/export"
    assert {e["clip_id"] for e in body["calendar"]} == {c["id"] for c in body["clips"]}
    assert all(1 <= e["day"] <= 14 for e in body["calendar"])


def test_contract_mock_job_is_always_done(client):
    body = client.get("/jobs/job_mock_001").json()
    jsonschema.validate(body, SCHEMA)
    assert body["status"] == "done"


def test_unknown_job_is_404(client):
    assert client.get("/jobs/nope").status_code == 404
    assert client.get("/jobs/nope/export").status_code == 404


def test_clip_without_samples_is_404(client):
    assert client.get("/clips/clip_01").status_code == 404


def test_clip_streams_with_range(client, samples):
    full = client.get("/clips/clip_02")
    assert full.status_code == 200
    assert full.headers["content-type"] == "video/mp4"
    assert full.content == samples[1].read_bytes()

    part = client.get("/clips/clip_04", headers={"Range": "bytes=10-19"})
    assert part.status_code == 206
    assert part.headers["content-range"] == "bytes 10-19/1000"
    assert part.content == samples[0].read_bytes()[10:20]


def test_clip_range_edge_cases(client, samples):
    # What a <video> sends first: open-ended range from the start.
    first = client.get("/clips/clip_01", headers={"Range": "bytes=0-"})
    assert first.status_code == 206
    assert first.headers["content-range"] == "bytes 0-999/1000"
    assert first.headers["accept-ranges"] == "bytes"

    tail = client.get("/clips/clip_01", headers={"Range": "bytes=-100"})
    assert tail.status_code == 206
    assert tail.content == samples[0].read_bytes()[-100:]

    assert client.get("/clips/clip_01", headers={"Range": "bytes=5000-"}).status_code == 416


def test_clip_head(client, samples):
    res = client.head("/clips/clip_03")
    assert res.status_code == 200
    assert res.headers["content-length"] == "1000"
    assert res.headers["accept-ranges"] == "bytes"
    assert res.content == b""


def test_clip_can_be_cached_and_revalidated(client, samples):
    res = client.get("/clips/clip_01")
    assert "no-store" not in res.headers["cache-control"]
    etag = res.headers["etag"]

    again = client.get("/clips/clip_01", headers={"If-None-Match": etag})
    assert again.status_code == 304
    assert again.content == b""
    assert again.headers["etag"] == etag

    # A stale ETag gets the file again.
    other = client.get("/clips/clip_01", headers={"If-None-Match": '"stale"'})
    assert other.status_code == 200
    assert other.content == samples[0].read_bytes()

    # If-Range with the current ETag keeps the range; a stale one gets the whole file.
    ok = client.get("/clips/clip_01", headers={"Range": "bytes=0-9", "If-Range": etag})
    assert ok.status_code == 206
    stale = client.get("/clips/clip_01", headers={"Range": "bytes=0-9", "If-Range": '"stale"'})
    assert stale.status_code == 200


def test_ten_clips_stream_at_once(client, samples):
    from concurrent.futures import ThreadPoolExecutor

    def fetch(n: int) -> bytes:
        res = client.get(f"/clips/clip_{n:02d}", headers={"Range": "bytes=0-"})
        assert res.status_code == 206
        return res.content

    with ThreadPoolExecutor(max_workers=10) as pool:
        bodies = list(pool.map(fetch, range(1, 11)))
    assert bodies == [samples[(n - 1) % 3].read_bytes() for n in range(1, 11)]


def test_export_waits_for_done(client, clock):
    job_id = upload(client).json()["id"]
    assert client.get(f"/jobs/{job_id}/export").status_code == 409


def test_export_zip(client, clock, samples):
    job_id = upload(client).json()["id"]
    clock.t += 60
    res = client.get(f"/jobs/{job_id}/export")
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
        names = set(zf.namelist())
        copy = json.loads(zf.read("copy_and_calendar.json"))
    assert len([n for n in names if n.endswith(".mp4")]) == 10
    assert copy["job_id"] == job_id
    assert len(copy["clips"]) == 10
    assert copy["calendar"]


def test_cors_allows_web_origin(client):
    res = client.options(
        "/jobs",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"},
    )
    assert res.status_code == 200
    assert res.headers["access-control-allow-origin"] in ("*", "http://localhost:3000")
