"""The mock of /auth/* and /admin/*, checked against contracts/admin.schema.json."""

import asyncio
import json
from datetime import timedelta

import jsonschema
import pytest
from fastapi.testclient import TestClient
from offbeat_api import accounts, admin_routes, main, mock, mock_admin

SCHEMA = json.loads(
    (mock.REPO_ROOT / "contracts" / "admin.schema.json").read_text(encoding="utf-8")
)
LOGIN = {"email": "admin@offbeat.test", "password": mock_admin.PASSWORD}
NEW = {
    "email": " Kai@Offbeat.test ",
    "password": "long enough",
    "name": "Kai",
    "invite_code": "MOCK-INVITE-KAI",
}


def check(res, name, status=200):
    assert res.status_code == status, res.text
    jsonschema.validate(res.json(), {"$ref": f"#/$defs/{name}", "$defs": SCHEMA["$defs"]})
    return res.json()


def fails(res, status, code):
    assert check(res, "error", status)["code"] == code


@pytest.fixture
def later(monkeypatch):
    """Stop the mock's clock and move it by hand."""
    start, moved = accounts.now(), [0.0]
    monkeypatch.setattr(accounts, "now", lambda: start + timedelta(seconds=moved[0]))

    def move(seconds):
        moved[0] += seconds

    return move


@pytest.fixture
def anyone(monkeypatch, later):
    monkeypatch.setenv("OFFBEAT_PIPELINE", "mock")
    monkeypatch.setattr(mock_admin, "_backend", None)
    return TestClient(main.app)


@pytest.fixture
def client(anyone):
    check(anyone.post("/auth/login", json=LOGIN), "user_answer")
    return anyone


# -- login ---------------------------------------------------------------------------------


def test_login_me_logout(anyone):
    fails(anyone.get("/auth/me"), 401, "no_session")
    res = anyone.post("/auth/login", json={**LOGIN, "email": "ADMIN@offbeat.test"})
    cookie = res.headers["set-cookie"]
    assert all(w in cookie for w in ("HttpOnly", "SameSite=lax", "Path=/", "Max-Age=604800"))
    assert "Secure" not in cookie
    assert check(anyone.get("/auth/me"), "user_answer") == res.json()
    assert anyone.post("/auth/logout").status_code == 204
    fails(anyone.get("/auth/me"), 401, "no_session")
    assert anyone.post("/auth/logout").status_code == 204


def test_cookie_is_secure_behind_https(anyone):
    res = anyone.post("/auth/login", json=LOGIN, headers={"X-Forwarded-Proto": "https"})
    assert "Secure" in res.headers["set-cookie"]


def test_session_ends_after_a_week(client, later):
    later(8 * 24 * 3600)
    fails(client.get("/auth/me"), 401, "no_session")


def test_wrong_logins_then_too_many(anyone, later):
    for email in (LOGIN["email"], "nobody@offbeat.test"):
        for _ in range(5):
            bad = {"email": email, "password": "nope"}
            fails(anyone.post("/auth/login", json=bad), 401, "wrong_login")
    res = anyone.post("/auth/login", json=LOGIN)
    fails(res, 429, "too_many_tries")
    assert 0 < int(res.headers["retry-after"]) <= 900
    later(901)
    assert anyone.post("/auth/login", json=LOGIN).status_code == 200


def test_register_with_an_invite(anyone):
    user = check(anyone.post("/auth/register", json=NEW), "user_answer", 201)["user"]
    assert user["email"] == "kai@offbeat.test"
    assert check(anyone.get("/auth/me"), "user_answer")["user"] == user
    fails(anyone.post("/auth/register", json=NEW), 403, "invalid_invite")  # used


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"invite_code": "nope"}, 403, "invalid_invite"),
        ({"email": "someone@offbeat.test"}, 403, "invalid_invite"),
        ({"email": LOGIN["email"], "invite_code": "MOCK-INVITE"}, 409, "email_taken"),
        ({"password": "short"}, 422, "invalid_input"),
        ({"email": "kai"}, 422, "invalid_input"),
        ({"name": "  "}, 422, "invalid_input"),
        ({"invite_code": None}, 422, "invalid_input"),
    ],
)
def test_register_refused(anyone, change, status, code):
    fails(anyone.post("/auth/register", json={**NEW, **change}), status, code)
    fails(anyone.get("/auth/me"), 401, "no_session")


def test_validation_error_never_repeats_the_password(anyone):
    res = anyone.post("/auth/register", json={**NEW, "password": "hunter2"})
    assert "hunter2" not in res.text


@pytest.mark.parametrize(
    ("headers", "ok"),
    [
        ({"Origin": "http://evil.example"}, False),
        ({"Origin": "null"}, False),
        ({"Origin": "http://testserver"}, True),
        ({"Origin": "http://localhost:3000", "X-Forwarded-Host": "localhost:3000"}, True),
    ],
)
def test_changes_from_another_site_are_refused(anyone, headers, ok):
    res = anyone.post("/auth/login", json=LOGIN, headers=headers)
    if ok:
        check(res, "user_answer")
    else:
        fails(res, 403, "bad_origin")


# -- dashboard -----------------------------------------------------------------------------


def test_everything_in_admin_needs_a_session(anyone):
    routes = [(method, r.path) for r in admin_routes.dashboard.routes for method in r.methods]
    assert len(routes) == 14
    for method, path in routes:
        fails(anyone.request(method, path), 401, "no_session")


def test_disabled_user_is_shut_out(client):
    other = TestClient(main.app)
    vera = {**LOGIN, "email": "vera@offbeat.test"}
    check(other.post("/auth/login", json=vera), "user_answer")
    url = "/admin/users/user_mock_002"
    assert check(client.patch(url, json={"disabled": True}), "user_answer")["user"]["disabled"]
    fails(other.get("/admin/queue"), 403, "account_disabled")
    fails(other.post("/auth/login", json=vera), 403, "account_disabled")
    check(client.patch(url, json={"disabled": False}), "user_answer")
    fails(other.get("/admin/queue"), 401, "no_session")  # the old session is over
    check(other.post("/auth/login", json=vera), "user_answer")

    own = "/admin/users/user_mock_001"
    fails(client.patch(own, json={"disabled": True}), 409, "own_account")
    fails(client.patch("/admin/users/nope", json={"disabled": True}), 404, "not_found")
    fails(client.patch(url, json={}), 422, "invalid_input")
    assert len(check(client.get("/admin/users"), "users")["users"]) == 3


def test_queue_moves_and_starts_over(client, later):
    seen = []
    for _ in range(11):
        queue = check(client.get("/admin/queue"), "queue")
        assert len(queue["running"]) == 1
        seen.append(queue["running"][0]["id"])
        later(5)
    assert list(dict.fromkeys(seen)) == ["job_mock_101", "job_mock_102", "job_mock_103"]
    assert seen[-1] == "job_mock_101"


def test_finished_job_has_its_clips_and_times(client, later):
    later(13)
    job = check(client.get("/admin/jobs/job_mock_101"), "job_detail")
    assert (job["status"], job["clip_count"], len(job["clips"])) == ("done", 10, 10)
    assert sum(job["stage_sec"].values()) == pytest.approx(job["duration_sec"])
    assert job["log_tail"]["audio"]
    waiting = check(client.get("/admin/jobs/job_mock_103"), "job_detail")
    assert waiting["status"] == "queued" and waiting["log_tail"] == {"audio": [], "render": []}
    match = check(client.get("/admin/jobs/match_mock_001"), "job_detail")
    assert match["clips"] == []
    fails(client.get("/admin/jobs/nope"), 404, "not_found")


def ids(client, query=""):
    return [j["id"] for j in check(client.get(f"/admin/jobs?{query}"), "jobs_page")["items"]]


def test_jobs_filter_search_and_pages(client):
    everything = ids(client)
    assert len(everything) == 8
    assert everything[-1] == "job_mock_004"
    assert ids(client, "status=failed") == ["job_mock_002", "job_mock_004"]
    assert ids(client, "status=running") == ["job_mock_101"]
    assert ids(client, "q=nova") == ["job_mock_101", "job_mock_001"]
    assert ids(client, "q=MATCH_") == ["match_mock_001"]
    assert ids(client, "q=nothing") == []

    found, cursor = [], ""
    while cursor is not None:
        res = check(client.get(f"/admin/jobs?limit=3&cursor={cursor}"), "jobs_page")
        found += [j["id"] for j in res["items"]]
        cursor = res["next_cursor"]
    assert found == everything
    for bad in ("status=nope", "limit=0", "limit=201", "limit=x", "cursor=x"):
        fails(client.get(f"/admin/jobs?{bad}"), 422, "invalid_input")


def test_cancel_retry_delete(client, later):
    url = "/admin/jobs/job_mock_101"
    fails(client.delete(url), 409, "wrong_state")
    fails(client.post(f"{url}/retry"), 409, "wrong_state")
    job = check(client.post(f"{url}/cancel"), "job")
    assert (job["status"], job["error"]) == ("failed", "Cancelled by an admin.")
    fails(client.post(f"{url}/cancel"), 409, "wrong_state")
    assert client.get("/admin/queue").json()["running"][0]["id"] == "job_mock_102"

    later(1)
    job = check(client.post(f"{url}/retry"), "job")
    assert (job["status"], job["attempt"], job["error"]) == ("queued", 2, None)
    assert client.get("/admin/queue").json()["queued"][-1]["id"] == "job_mock_101"
    assert client.delete(url).status_code == 204
    fails(client.get(url), 404, "not_found")
    later(100)
    assert len(client.get("/admin/queue").json()["running"]) == 1


def test_queue_can_be_emptied(client):
    for n in (102, 103, 101):
        assert client.post(f"/admin/jobs/job_mock_{n}/cancel").status_code == 200
        assert client.delete(f"/admin/jobs/job_mock_{n}").status_code == 204
    queue = check(client.get("/admin/queue"), "queue")
    assert queue["running"] == queue["queued"] == []


def test_invites(client, later):
    invite = check(client.post("/admin/invites", json={"email": "X@y.test"}), "invite", 201)
    assert invite["email"] == "x@y.test"
    later(1)  # the list is newest first
    check(client.post("/admin/invites"), "invite", 201)
    fails(client.post("/admin/invites", json={"email": "x"}), 422, "invalid_input")
    codes = [i["code"] for i in check(client.get("/admin/invites"), "invites")["invites"]]
    assert len(codes) == 4 and codes[1] == invite["code"]
    assert client.delete(f"/admin/invites/{invite['code']}").status_code == 204
    fails(client.delete(f"/admin/invites/{invite['code']}"), 404, "not_found")


def test_stats_and_audit(client):
    stats = check(client.get("/admin/stats"), "stats")
    assert stats["queue_length"] == 2
    client.post("/admin/jobs/job_mock_102/cancel")
    first = check(client.get("/admin/audit?limit=2"), "audit_page")
    assert [e["action"] for e in first["items"]] == ["job_cancelled", "login"]
    client.post("/admin/invites")  # a new entry does not move the next page
    second = check(client.get(f"/admin/audit?limit=2&cursor={first['next_cursor']}"), "audit_page")
    assert [e["action"] for e in second["items"]] == ["login", "login_failed"]


def test_stream(monkeypatch, later):
    monkeypatch.setattr(mock_admin, "STREAM_EVERY", 0.01)
    monkeypatch.setattr(admin_routes, "PING_EVERY", 0.05)
    jobs, allowed = mock_admin.MockJobs(), [True]

    async def read():
        stream = admin_routes.events(jobs, lambda: allowed[0])
        start = [await anext(stream) for _ in range(3)]
        later(13)
        rest = []
        async for event in stream:
            rest.append(event)
            if event.startswith("event: ping"):
                allowed[0] = False  # logged out: the stream ends at the next ping
        return start, rest

    start, rest = asyncio.run(asyncio.wait_for(read(), 5))
    assert rest.count("event: ping\ndata: {}\n\n") == 1
    seen = []
    for event in (*start, *(e for e in rest if "ping" not in e)):
        name, data, *end = event.split("\n")
        assert name == "event: job" and end == ["", ""]
        seen.append(json.loads(data.removeprefix("data: ")))
        jsonschema.validate(seen[-1], {"$ref": "#/$defs/job", "$defs": SCHEMA["$defs"]})
    assert [j["id"][-3:] for j in seen[:3]] == ["101", "102", "103"]
    ended = {(j["id"][-3:], j["status"]) for j in seen[3:]}
    assert ended == {("101", "done"), ("102", "analyzing")}


def test_other_endpoints_keep_their_errors(anyone):
    assert "detail" in anyone.post("/brand/matches").json()
