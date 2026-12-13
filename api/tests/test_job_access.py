"""Making a job needs a login, and only its owner and the admins can open it."""

import json

import pytest
from answers import fails
from fastapi.testclient import TestClient
from offbeat_api import accounts, job_access, main, mock
from people import mock_client
from test_admin import (  # noqa: F401
    BRIEF,
    anyone,
    client,
    held,
    restart,
    stages,
    user,
    wait_for,
)
from test_pipeline import upload, wait_done

# ruff: noqa: F811 (the fixtures of test_admin.py)
AD = {"ad_video": ("ad.mp4", b"video", "video/mp4")}


def send(who, path):
    return upload(who) if path == "/jobs" else who.post(path, data=BRIEF, files=AD)


MAKING = pytest.mark.parametrize("path", ["/jobs", "/brand/matches"])


def stored(folder):
    """The files of jobs, not the database."""
    return [p for name in ("jobs", "matches") for p in (folder / name).rglob("*") if p.is_file()]


@pytest.fixture
def no_reading(monkeypatch):
    """Reading a request puts its upload in a temporary file, so a refused one is not read."""

    def opened(*_, **__):
        raise AssertionError("the upload was read")

    monkeypatch.setattr("starlette.requests.Request.form", opened)


@MAKING
def test_no_session_no_job(anyone, client, tmp_path, no_reading, path):
    stranger = TestClient(main.app)
    fails(send(stranger, path), 401, "no_session")
    stranger.cookies.set("offbeat_session", "made up")
    fails(send(stranger, path), 401, "no_session")
    assert stored(tmp_path) == []
    assert client.get("/admin/jobs").json()["items"] == []
    assert stranger.get("/health").status_code == 200


def test_the_check_of_the_test_above_works(client, no_reading):
    assert upload(client).status_code == 400  # what FastAPI makes of an error while reading


@MAKING
def test_refused_for_other_reasons(client, user, tmp_path, monkeypatch, no_reading, path):
    res = user.post(path, data=BRIEF, files=AD, headers={"Origin": "https://evil.test"})
    fails(res, 403, "bad_origin")

    def down(*_, **__):
        raise accounts.OperationalError("select", {}, Exception("x"))

    with monkeypatch.context() as broken:
        broken.setattr(main._accounts.engine, "begin", down)
        fails(send(user, path), 503, "not_ready")
    main._accounts.down_until = 0

    client.patch(f"/admin/users/{user.me['id']}", json={"disabled": True})
    fails(send(user, path), 403, "account_disabled")
    assert stored(tmp_path) == []


def test_only_the_owner_and_admins_open_a_job(client, user, monkeypatch):
    other = TestClient(main.app)
    new = {"email": "other@x.test", "password": "a long password", "name": "O"}
    assert other.post("/auth/register", json=new).status_code == 201
    stranger = TestClient(main.app)

    job = wait_done(user, upload(user).json()["id"])
    match_id = user.post("/brand/matches", data=BRIEF).json()["match_id"]
    urls = [f"/jobs/{job['id']}", job["clips"][0]["url"], job["export_zip_url"]]
    urls.append(f"/brand/matches/{match_id}")

    def check():
        for url in urls:
            for who in (user, client):
                assert who.get(url).status_code == 200, url
            unknown = stranger.get(url.replace("job_", "job_x").replace("match_", "match_x"))
            for who in (other, stranger):
                fails(who.get(url), 404, "not_found")
                assert who.get(url).json() == unknown.json()
        assert other.head(urls[1]).status_code == 404
        for part in ("cuts/15", "video"):
            fails(other.get(f"{urls[3]}/tracks/track_01/{part}"), 404, "not_found")

    check()
    for store in (main._runner, main._matches):
        store.pool.shutdown()
    cookies = [(who, dict(who.cookies)) for who in (client, user, other)]
    restart(monkeypatch)
    main.runner(), main.matches()
    assert all(dict(who.cookies) == before for who, before in cookies)
    check()

    user.post("/auth/logout")
    fails(user.get(urls[0]), 404, "not_found")


def test_a_stranger_does_not_continue_an_interrupted_job(client, user, stages, monkeypatch):
    [job_id] = held(user, stages)
    main._runner.save_job = lambda job: None  # this server is gone
    restart(monkeypatch)
    fails(TestClient(main.app).get(f"/jobs/{job_id}"), 404, "not_found")
    assert main._runner.jobs[job_id].interrupted
    # it does not count for the limit either, or its owner could not send anything
    assert main.admin_backend().jobs.active(user.me["id"]) == 0
    stages.go.set()
    assert wait_done(user, job_id)["status"] == "done"


def test_old_jobs_stay_open(client, monkeypatch):
    job_id = upload(client).json()["id"]
    wait_done(client, job_id)
    match_id = client.post("/brand/matches", data=BRIEF).json()["match_id"]
    main._runner.pool.shutdown(), main._matches.pool.shutdown()
    for path in (
        main._runner.jobs[job_id].dir / "job.json",
        main._matches.matches[match_id].dir / "match.json",
    ):
        state = json.loads(path.read_text(encoding="utf-8"))
        del state["owner"]  # as they were saved before accounts
        path.write_text(json.dumps(state), encoding="utf-8")
    stranger = restart(monkeypatch)
    job = stranger.get(f"/jobs/{job_id}").json()
    assert stranger.get(job["clips"][0]["url"]).status_code == 200
    assert stranger.get(job["export_zip_url"]).status_code == 200
    assert stranger.get(f"/brand/matches/{match_id}").status_code == 200


def test_two_jobs_at_a_time(client, user, stages, tmp_path, monkeypatch):
    first, second = held(user, stages, 2)
    before = len(stored(tmp_path))
    for path in ("/jobs", "/brand/matches"):
        fails(send(user, path), 429, "too_many_jobs")
    assert len(stored(tmp_path)) == before
    for _ in range(3):  # an admin has no limit
        assert upload(client).status_code == 202
    client.post(f"/admin/jobs/{second}/cancel")
    assert upload(user).status_code == 202
    stages.go.set()
    wait_for(client, first, "done")


def test_uploads_count_and_are_let_go(client, user, stages):
    assert upload(user, [("audio", ("a.txt", b"x", "text/plain"))]).status_code == 422
    assert not job_access._uploading
    job_access._uploading[user.me["id"]] = 2  # two that are still arriving
    try:
        fails(upload(user), 429, "too_many_jobs")
    finally:
        job_access._uploading.clear()
    assert upload(user).status_code == 202
    assert not job_access._uploading


def test_a_used_session_is_renewed(client, user, monkeypatch):
    later = accounts.now() + 2 * accounts.RENEW_AFTER
    monkeypatch.setattr(accounts, "now", lambda: later)
    res = upload(user)
    assert res.status_code == 202 and "Max-Age=604800" in res.headers["set-cookie"]
    assert "set-cookie" not in upload(user).headers


# -- the mock ----------------------------------------------------------------------------


@pytest.fixture
def mocked(monkeypatch, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"video")
    monkeypatch.setenv("OFFBEAT_PIPELINE", "mock")
    monkeypatch.setenv("MOCK_CLIPS_DIR", str(tmp_path))
    monkeypatch.setattr(main, "store", mock.MockStore())
    monkeypatch.setattr(main.mock_admin, "_backend", None)
    return mock_client("user@offbeat.test")


def test_mock_does_the_same(mocked, monkeypatch):
    stranger, admin = TestClient(main.app), mock_client()
    for path in ("/jobs", "/brand/matches"):
        fails(send(stranger, path), 401, "no_session")
    job_id, match_id = upload(mocked).json()["id"], send(mocked, "/brand/matches").json()
    fails(send(mocked, "/jobs"), 429, "too_many_jobs")
    assert upload(admin).status_code == 202

    end = mock.now() + 1000
    monkeypatch.setattr(mock, "now", lambda: end)
    assert upload(mocked).status_code == 202
    job = mocked.get(f"/jobs/{job_id}").json()
    match = f"/brand/matches/{match_id['match_id']}"
    for url in (
        f"/jobs/{job_id}",
        job["export_zip_url"],
        match,
        f"{match}/tracks/track_01/cuts/15",
        "/jobs/job_mock_001",
        "/brand/matches/match_mock_001",
    ):
        assert mocked.get(url).status_code == admin.get(url).status_code == 200, url
        fails(stranger.get(url), 404, "not_found")
    assert stranger.get("/jobs/job_mock_003").status_code == 200  # has no owner
    assert stranger.get(job["clips"][0]["url"]).status_code == 200  # samples are nobody's
