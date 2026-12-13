"""The mock of /auth/*, /account/* and /admin/*, checked against the schemas in contracts/."""

import asyncio
import json
from datetime import timedelta

import pytest
from answers import check, fails, matches
from fastapi.testclient import TestClient
from offbeat_api import account_routes, accounts, admin_routes, main, mock_admin

LOGIN = {"email": "admin@offbeat.test", "password": mock_admin.PASSWORD}
USER = {**LOGIN, "email": "user@offbeat.test"}
NEW = {
    "email": " Kai@Offbeat.test ",
    "password": "long enough",
    "name": "Kai",
    "invite_code": "MOCK-INVITE-KAI",
}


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


@pytest.fixture
def user(anyone):
    """Logged in without being an admin."""
    check(anyone.post("/auth/login", json=USER), "user_answer")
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
    assert (user["email"], user["role"]) == ("kai@offbeat.test", "admin")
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
        ({"email": USER["email"], "invite_code": None}, 409, "email_taken"),
    ],
)
def test_register_refused(anyone, change, status, code):
    fails(anyone.post("/auth/register", json={**NEW, **change}), status, code)
    fails(anyone.get("/auth/me"), 401, "no_session")


@pytest.mark.parametrize("change", [{}, {"invite_code": None}, {"invite_code": " "}])
def test_anyone_can_register_as_a_user(anyone, change):
    new = {k: v for k, v in NEW.items() if k != "invite_code"} | change
    user = check(anyone.post("/auth/register", json=new), "user_answer", 201)["user"]
    assert user["role"] == "user"
    assert check(anyone.get("/account/jobs"), "account_jobs")["items"] == []
    fails(anyone.get("/admin/queue"), 403, "not_admin")


def test_too_many_new_accounts(anyone, later):
    def register(n):
        new = {"email": f"u{n}@x.test", "password": "long enough", "name": "U"}
        return anyone.post("/auth/register", json=new)

    for _ in range(7):  # these make no account, so they do not count
        fails(
            anyone.post("/auth/register", json={**NEW, "invite_code": "x"}), 403, "invalid_invite"
        )
    for n in range(5):
        check(register(n), "user_answer", 201)
    res = register(5)
    fails(res, 429, "too_many_tries")
    assert 0 < int(res.headers["retry-after"]) <= 3600
    later(3601)
    check(register(5), "user_answer", 201)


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


# -- my account ----------------------------------------------------------------------------


def test_account_needs_a_session(anyone):
    routes = [(m, r.path) for r in account_routes.account.routes for m in r.methods]
    assert len(routes) == 5
    for method, path in routes:
        fails(anyone.request(method, path), 401, "no_session")


def test_profile(user):
    before = check(user.get("/account"), "user_answer")["user"]
    assert (before["email"], before["role"]) == (USER["email"], "user")
    changed = check(user.patch("/account", json={"name": " Nova K "}), "user_answer")["user"]
    assert changed == {**before, "name": "Nova K"}
    fails(user.patch("/account", json={"name": " "}), 422, "invalid_input")
    # only the name: nobody makes themselves an admin
    user.patch("/account", json={"name": "Nova", "role": "admin", "disabled": True})
    assert check(user.get("/account"), "user_answer")["user"] == {**before, "name": "Nova"}


def test_new_password_ends_the_other_sessions(user, later):
    other = TestClient(main.app)
    check(other.post("/auth/login", json=USER), "user_answer")
    change = {"current_password": USER["password"], "new_password": "another password"}
    fails(
        user.post("/account/password", json={**change, "new_password": "x"}), 422, "invalid_input"
    )
    wrong = {**change, "current_password": "nope"}
    for _ in range(5):
        fails(user.post("/account/password", json=wrong), 403, "wrong_password")
    fails(user.post("/account/password", json=change), 429, "too_many_tries")
    later(901)
    assert user.post("/account/password", json=change).status_code == 204
    check(user.get("/account"), "user_answer")
    fails(other.get("/account"), 401, "no_session")
    fails(other.post("/auth/login", json=USER), 401, "wrong_login")
    check(other.post("/auth/login", json={**USER, "password": "another password"}), "user_answer")


def send_job(client):
    files = [("audio", ("a.mp3", b"ID3", "audio/mpeg")), ("media", ("a.jpg", b"x", "image/jpeg"))]
    return client.post("/jobs", files=files, data={"artist_name": "Nova"}).json()["id"]


def send_match(client):
    brief = {"brief": "beer, upbeat", "length": "15"}
    return client.post("/brand/matches", data=brief).json()["match_id"]


def test_my_jobs_and_matches(user, later):
    jobs = check(user.get("/account/jobs"), "account_jobs")["items"]
    assert [j["id"] for j in jobs] == ["job_mock_101", "job_mock_001", "job_mock_002"]
    for job in jobs:  # every link opens and says the same
        opened = user.get(job["url"]).json()
        assert (opened["id"], opened["status"]) == (job["id"], job["status"])
        assert len(opened["clips"]) == job["clip_count"]
    later(1)
    job_id, match_id = send_job(user), send_match(user)
    first = check(user.get("/account/jobs?limit=1"), "account_jobs")
    assert [j["id"] for j in first["items"]] == [job_id]
    rest = check(user.get(f"/account/jobs?cursor={first['next_cursor']}"), "account_jobs")
    assert rest["items"][0]["id"] == "job_mock_101" and rest["next_cursor"] is None
    mine = check(user.get("/account/matches"), "account_matches")["items"]
    assert [(m["id"], m["length"]) for m in mine] == [(match_id, 15), ("match_mock_001", 30)]
    assert mine[0]["brief"] == "beer, upbeat"
    assert len(user.get(mine[1]["url"]).json()["results"]) == mine[1]["track_count"]
    fails(user.get("/account/jobs?limit=0"), 422, "invalid_input")
    fails(user.get("/account/matches?cursor=x"), 422, "invalid_input")


def test_jobs_of_others_are_not_mine(user):
    job_id = send_job(user)
    stranger = TestClient(main.app)
    check(stranger.post("/auth/login", json=LOGIN), "user_answer")
    assert check(stranger.get("/account/jobs"), "account_jobs")["items"] == []
    assert check(stranger.get("/account/matches"), "account_matches")["items"] == []
    theirs = send_job(stranger)
    fails(user.get(f"/jobs/{theirs}"), 404, "not_found")
    mine = [j["id"] for j in user.get("/account/jobs").json()["items"]]
    assert job_id in mine and theirs not in mine


# -- dashboard -----------------------------------------------------------------------------


def test_everything_in_admin_needs_a_session(anyone):
    routes = [(method, r.path) for r in admin_routes.dashboard.routes for method in r.methods]
    assert len(routes) == 17
    for method, path in routes:
        fails(anyone.request(method, path), 401, "no_session")
    check(anyone.post("/auth/login", json=USER), "user_answer")
    for method, path in routes:
        fails(anyone.request(method, path), 403, "not_admin")


def test_promote_and_demote(client):
    other = TestClient(main.app)
    check(other.post("/auth/login", json=USER), "user_answer")
    url = "/admin/users/user_mock_004"
    for role, status in (("admin", 200), ("user", 403)):
        assert check(client.patch(url, json={"role": role}), "user_answer")["user"]["role"] == role
        assert other.get("/admin/queue").status_code == status  # no new login needed
    log = check(client.get("/admin/audit?limit=2"), "audit_page")["items"]
    assert [e["action"] for e in log] == ["user_demoted", "user_promoted"]
    assert {e["target"] for e in log} == {USER["email"]}
    fails(client.patch("/admin/users/user_mock_001", json={"role": "user"}), 409, "own_account")
    fails(client.patch(url, json={"role": "boss"}), 422, "invalid_input")


def test_users_by_role_with_their_jobs(client):
    people = check(client.get("/admin/users"), "users")["users"]
    assert [(u["role"], u["job_count"]) for u in people] == [
        ("admin", 0),
        ("admin", 1),
        ("user", 0),
        ("user", 4),
    ]
    only = check(client.get("/admin/users?role=user"), "users")["users"]
    assert only == people[2:]
    fails(client.get("/admin/users?role=boss"), 422, "invalid_input")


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
    assert len(check(client.get("/admin/users"), "users")["users"]) == 4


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
        matches(seen[-1], "job")
    assert [j["id"][-3:] for j in seen[:3]] == ["101", "102", "103"]
    ended = {(j["id"][-3:], j["status"]) for j in seen[3:]}
    assert ended == {("101", "done"), ("102", "analyzing")}


def test_other_endpoints_keep_their_errors(anyone):
    check(anyone.post("/auth/login", json=USER), "user_answer")
    assert "detail" in anyone.post("/brand/matches").json()


def test_job_output(client, later):
    later(13)
    url = "/admin/jobs/job_mock_101/output"
    files = {f["name"]: f for f in check(client.get(url), "job_output")["files"]}
    assert {"api.log", "audio.log", "render.out", "job.json", "input/track.wav"} <= files.keys()
    for name, file in files.items():
        res = client.get(f"{url}/{name}")
        assert res.status_code == 200 and len(res.content) > 0, name
        assert res.headers["content-type"].startswith("text/plain") == (file["kind"] != "media")
    assert client.get(f"{url}/audio.log?tail=1").text.count("\n") == 1
    fails(client.get(f"{url}/nope"), 404, "not_found")
    for job in client.get("/admin/jobs").json()["items"]:
        check(client.get(f"/admin/jobs/{job['id']}/output"), "job_output")
