"""The admin dashboard on real jobs, with the audio and render stages replaced by fakes."""

import asyncio
import json
import threading
import time

import pytest
from answers import check, fails, matches
from fastapi.testclient import TestClient
from offbeat_api import accounts, admin_jobs, admin_routes, brand, jobstore, main, pipeline
from test_pipeline import fake_analyze, fake_render, upload, wait_done

BOSS = {"email": "boss@x.test", "password": "a long password"}
BRIEF = {"brief": "beer, upbeat", "length": "15"}


class Stages:
    """Fake stages that can wait or fail."""

    def __init__(self):
        self.go = threading.Event()
        self.go.set()
        self.reached = threading.Event()
        self.fail = False
        self.analyzed = 0

    def analyze(self, audio, out, tick, lyrics):
        self.analyzed += 1
        (out.parent / "audio.log").write_text("".join(f"line {n}\n" for n in range(300)))
        self.reached.set()
        assert self.go.wait(20)
        return fake_analyze(audio, out, tick)

    def render(self, *args):
        if self.fail:
            raise RuntimeError("ffmpeg broke")
        (args[3].parent / "render.log").write_text("rendered\n")
        return fake_render(*args)


@pytest.fixture
def stages(monkeypatch):
    stages = Stages()
    monkeypatch.setenv("OFFBEAT_FACES", "0")
    monkeypatch.setattr(pipeline, "analyze_track", stages.analyze)
    monkeypatch.setattr(pipeline, "render_clips", stages.render)
    yield stages
    stages.go.set()
    for store in (main._runner, main._matches):  # nothing left to run into the next test
        if store:
            store.pool.shutdown(cancel_futures=True)


@pytest.fixture
def anyone(stages, monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("ADMIN_INVITE_CODE", "first")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("OFFBEAT_PIPELINE", raising=False)
    return restart(monkeypatch)


def restart(monkeypatch):
    for name in ("_runner", "_matches", "_accounts"):
        monkeypatch.setattr(main, name, None)
    monkeypatch.setattr(main, "_accounts_down_until", 0.0)
    return TestClient(main.app)


@pytest.fixture
def client(anyone):
    new = {**BOSS, "name": "Boss", "invite_code": "first"}
    check(anyone.post("/auth/register", json=new), "user_answer", 201)
    return anyone


def held(client, stages, count=1):
    """Jobs, the first of them stuck in its analysis."""
    stages.go.clear()
    stages.reached.clear()
    jobs = [upload(client).json()["id"] for _ in range(count)]
    assert stages.reached.wait(10)
    return jobs


def wait_for(client, job_id, status):
    for _ in range(500):
        job = client.get(f"/admin/jobs/{job_id}").json()
        if job["status"] == status:
            return job
        time.sleep(0.02)
    raise AssertionError(job)


def test_no_login_no_admin_but_the_public_part_is_open(anyone):
    for path in ("queue", "queue/stream", "jobs", "stats", "users", "invites", "audit"):
        fails(anyone.get(f"/admin/{path}"), 401, "no_session")
    job = wait_done(anyone, upload(anyone).json()["id"])
    assert len(job["clips"]) == 10


def test_finished_job(client):
    job_id = upload(client).json()["id"]
    public = wait_done(client, job_id)
    job = check(client.get(f"/admin/jobs/{job_id}"), "job_detail")
    assert (job["status"], job["kind"], job["artist_name"]) == ("done", "clips", "Nova")
    assert job["clips"] == public["clips"] and job["clip_count"] == 10
    assert None not in job["stage_sec"].values()
    assert sum(job["stage_sec"].values()) == pytest.approx(job["duration_sec"], abs=0.3)
    assert job["created_at"] <= job["started_at"] <= job["finished_at"]
    assert job["log_tail"]["audio"][-1] == "line 299" and len(job["log_tail"]["audio"]) == 200
    assert job["log_tail"]["render"] == ["rendered"]
    [listed] = check(client.get("/admin/jobs?q=nova"), "jobs_page")["items"]
    assert listed["id"] == job_id


def test_queue_and_stats(client, stages):
    first, second, third = held(client, stages, 3)
    queue = check(client.get("/admin/queue"), "queue")
    assert queue["max_jobs"] == 1
    assert [j["id"] for j in queue["running"]] == [first]
    assert [j["id"] for j in queue["queued"]] == [second, third]
    stats = check(client.get("/admin/stats"), "stats")
    assert (stats["jobs_total"], stats["jobs_24h"], stats["queue_length"]) == (3, 3, 2)
    assert stats["avg_job_sec_24h"] is None and stats["storage_used_bytes"] > 0


def test_cancel_a_queued_job(client, stages):
    _, queued = held(client, stages, 2)
    job = check(client.post(f"/admin/jobs/{queued}/cancel"), "job")
    assert (job["status"], job["error"]) == ("failed", "Cancelled by an admin.")
    assert client.get(f"/jobs/{queued}").json()["status"] == "failed"
    fails(client.post(f"/admin/jobs/{queued}/cancel"), 409, "wrong_state")
    stages.go.set()
    time.sleep(0.5)
    assert stages.analyzed == 1  # it never started


def test_cancel_a_running_job_stops_it_after_the_stage(client, stages):
    [job_id] = held(client, stages)
    fails(client.delete(f"/admin/jobs/{job_id}"), 409, "wrong_state")
    assert check(client.post(f"/admin/jobs/{job_id}/cancel"), "job")["status"] == "analyzing"
    stages.go.set()
    job = wait_for(client, job_id, "failed")
    assert job["error"] == "Cancelled by an admin." and job["stage_sec"]["render"] is None


def test_cancelled_then_retried_job_runs_once(client, stages):
    first, second = held(client, stages, 2)
    client.post(f"/admin/jobs/{second}/cancel")
    job = check(client.post(f"/admin/jobs/{second}/retry"), "job")
    assert (job["status"], job["attempt"], job["error"]) == ("queued", 2, None)
    fails(client.post(f"/admin/jobs/{second}/retry"), 409, "wrong_state")
    stages.go.set()
    assert len(wait_done(client, second)["clips"]) == 10
    time.sleep(0.2)
    assert stages.analyzed == 2  # one for each job: the cancelled try did not run too


def test_retry_a_failed_job(client, stages):
    stages.fail = True
    job_id = upload(client).json()["id"]
    assert "ffmpeg broke" in wait_for(client, job_id, "failed")["error"]
    assert check(client.get("/admin/stats"), "stats")["failed_24h"] == 1
    stages.fail = False
    client.post(f"/admin/jobs/{job_id}/retry")
    job = wait_for(client, job_id, "done")
    assert stages.analyzed == 1  # the finished analysis is used again
    assert job["log_tail"]["audio"] and job["attempt"] == 2
    assert client.get(job["clips"][0]["url"]).status_code == 200


def test_delete_a_job(client, stages, monkeypatch, tmp_path):
    job_id = upload(client).json()["id"]
    clip = wait_done(client, job_id)["clips"][0]["url"]
    assert client.delete(f"/admin/jobs/{job_id}").status_code == 204
    assert not (tmp_path / "jobs" / job_id).exists()
    assert client.get(f"/jobs/{job_id}").status_code == 404
    assert client.get(clip).status_code == 404
    fails(client.get(f"/admin/jobs/{job_id}"), 404, "not_found")

    _, queued = held(client, stages, 2)
    assert client.delete(f"/admin/jobs/{queued}").status_code == 204
    stages.go.set()
    time.sleep(0.5)
    assert not (tmp_path / "jobs" / queued).exists()
    assert stages.analyzed == 2


def test_after_a_restart(client, stages, monkeypatch):
    done = upload(client).json()["id"]
    wait_done(client, done)
    before = client.get(f"/admin/jobs/{done}").json()
    stuck, cancelled = held(client, stages, 2)
    client.post(f"/admin/jobs/{cancelled}/cancel")
    main._runner.save_job = lambda job: None  # the old server is gone

    again = restart(monkeypatch)
    fails(again.get("/admin/queue"), 401, "no_session")
    again.cookies = client.cookies  # sessions survive
    assert check(again.get(f"/admin/jobs/{done}"), "job_detail") == before
    assert again.get(f"/admin/jobs/{cancelled}").json()["status"] == "failed"
    # one nobody asked for yet is listed, but it is not in the queue and does not start
    assert again.get(f"/admin/jobs/{stuck}").json()["status"] == "queued"
    assert check(again.get("/admin/queue"), "queue")["queued"] == []
    assert again.delete(f"/admin/jobs/{stuck}").status_code == 204


def test_cancel_is_remembered_if_the_server_stops_first(client, stages, monkeypatch):
    [job_id] = held(client, stages)
    client.post(f"/admin/jobs/{job_id}/cancel")
    main._runner.save_job = lambda job: None
    again = restart(monkeypatch)
    assert again.get(f"/jobs/{job_id}").json()["status"] == "failed"


def test_retries_do_not_count_as_restarts(client, stages, monkeypatch):
    stages.fail = True
    job_id = upload(client).json()["id"]
    for _ in range(4):
        wait_for(client, job_id, "failed")
        client.post(f"/admin/jobs/{job_id}/retry")
    wait_for(client, job_id, "failed")
    stages.fail = False
    path = main._runner.jobs[job_id].dir / "job.json"
    time.sleep(0.2)
    state = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**state, "status": "rendering"}), encoding="utf-8")
    again = restart(monkeypatch)
    assert wait_done(again, job_id)["status"] == "done"


def test_jobs_saved_before_this_existed_still_load(client, monkeypatch):
    job_id = upload(client).json()["id"]
    wait_done(client, job_id)
    path = main._runner.jobs[job_id].dir / "job.json"
    time.sleep(0.2)
    state = json.loads(path.read_text(encoding="utf-8"))
    for name in ("first_attempt", "cancelled", *[s for s in jobstore.SAVED if s.endswith("_at")]):
        del state[name]
    del state["stage_sec"]
    path.write_text(json.dumps(state), encoding="utf-8")
    again = restart(monkeypatch)
    again.cookies = client.cookies
    job = check(again.get(f"/admin/jobs/{job_id}"), "job_detail")
    assert job["status"] == "done" and job["duration_sec"] is None


def test_brand_match(client, monkeypatch):
    go, results = threading.Event(), []
    monkeypatch.setattr(brand.matching, "match", lambda *_: results)
    monkeypatch.setattr(brand.Matches, "cut", lambda *_: results)
    monkeypatch.setattr(brand, "load_catalogue", lambda: go.wait(20) and Empty())
    match_id = client.post("/brand/matches", data=BRIEF).json()["match_id"]
    job = wait_for(client, match_id, "ranking")
    assert job["kind"] == "brand_match" and job["clips"] == []
    check(client.post(f"/admin/jobs/{match_id}/cancel"), "job")
    go.set()
    assert wait_for(client, match_id, "failed")["error"] == "Cancelled by an admin."
    public = client.get(f"/brand/matches/{match_id}").json()
    assert (public["status"], public["error"]) == ("failed", "Cancelled by an admin.")
    check(client.post(f"/admin/jobs/{match_id}/retry"), "job")
    assert wait_for(client, match_id, "done")["attempt"] == 2
    check(client.get(f"/admin/jobs/{match_id}"), "job_detail")
    assert client.delete(f"/admin/jobs/{match_id}").status_code == 204
    assert client.get(f"/brand/matches/{match_id}").status_code == 404


class Empty:
    tracks = []


def test_actions_are_in_the_audit_log(client, stages):
    _, queued = held(client, stages, 2)
    client.post(f"/admin/jobs/{queued}/cancel")
    client.post(f"/admin/jobs/{queued}/retry")
    client.delete(f"/admin/jobs/{queued}")
    client.post(f"/admin/jobs/{queued}/cancel")  # unknown now: not an action
    items = check(client.get("/admin/audit"), "audit_page")["items"]
    assert [(i["action"], i["target"]) for i in items[:3]] == [
        ("job_deleted", queued),
        ("job_retried", queued),
        ("job_cancelled", queued),
    ]
    assert len(items) == 4 and items[0]["user_email"] == BOSS["email"]


def test_stream_follows_a_real_job(client, stages, monkeypatch):
    monkeypatch.setattr(admin_routes, "PING_EVERY", 0.3)
    [job_id] = held(client, stages)
    jobs = admin_jobs.AdminJobs(main.runner(), main.matches())

    async def read():
        seen, pings = [], 0
        async for event in admin_routes.events(jobs, lambda: True):
            if event.startswith("event: ping"):
                pings += 1
                stages.go.set()
                continue
            job = json.loads(event.split("data: ")[1])
            matches(job, "job")
            seen.append(job["status"])
            if job["status"] == "done":
                return seen, pings

    seen, pings = asyncio.run(asyncio.wait_for(read(), 15))
    assert pings >= 1
    assert list(dict.fromkeys(seen))[0] == "analyzing" and seen[-1] == "done"
    assert not jobstore.feed.watchers


def test_streams_end_when_the_server_stops(client, stages, monkeypatch):
    held(client, stages)
    jobs = admin_jobs.AdminJobs(main.runner(), main.matches())

    async def read():
        stream = admin_routes.events(jobs, lambda: True)
        await anext(stream)
        threading.Timer(0.2, jobstore.feed.close).start()
        return [event async for event in stream]

    monkeypatch.setattr(jobstore.feed, "closed", False)
    asyncio.run(asyncio.wait_for(read(), 5))


# -- the database --------------------------------------------------------------------------


def test_public_part_works_without_the_database(anyone, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:secret@127.0.0.1:1/none")
    start = time.monotonic()
    for _ in range(3):
        res = anyone.post("/auth/login", json=BOSS)
        fails(res, 503, "not_ready")
        assert "secret" not in res.text
    assert time.monotonic() - start < 10  # it does not wait for the database every time
    assert wait_done(anyone, upload(anyone).json()["id"])["status"] == "done"


def test_database_that_goes_away_and_comes_back(client, monkeypatch):
    def down(*_, **__):
        raise accounts.OperationalError("select", {}, Exception("secret address"))

    database = main._accounts
    with monkeypatch.context() as broken:
        broken.setattr(database.engine, "begin", down)
        res = client.get("/auth/me")
        fails(res, 503, "not_ready")
        assert "secret" not in res.text
    fails(client.get("/auth/me"), 503, "not_ready")  # not asked again right away
    database.down_until = 0
    check(client.get("/auth/me"), "user_answer")


# -- whose job is it ---------------------------------------------------------------------


@pytest.fixture
def user(client):
    """A plain user, next to the admin of `client`."""
    other = TestClient(main.app)
    new = {"email": "nova@x.test", "password": "a long password", "name": "Nova"}
    me = check(other.post("/auth/register", json=new), "user_answer", 201)["user"]
    other.me = {"id": me["id"], "email": me["email"]}
    return other


def test_jobs_belong_to_who_sent_them(client, user, monkeypatch):
    mine = upload(user).json()["id"]
    assert len(wait_done(user, mine)["clips"]) == 10
    anonymous = upload(TestClient(main.app)).json()["id"]
    wait_done(user, anonymous)
    match_id = user.post("/brand/matches", data=BRIEF).json()["match_id"]
    main._matches.pool.shutdown()  # it fails without a catalogue, but it is still mine

    def same_everywhere():
        [job] = check(user.get("/account/jobs"), "account_jobs")["items"]
        assert (job["id"], job["status"], job["clip_count"]) == (mine, "done", 10)
        assert user.get(job["url"]).json()["id"] == mine
        [match] = check(user.get("/account/matches"), "account_matches")["items"]
        assert (match["id"], match["brief"], match["length"]) == (match_id, "beer, upbeat", 15)
        for path in ("jobs", "matches"):
            assert client.get(f"/account/{path}").json()["items"] == []
        owners = {j["id"]: j["owner"] for j in client.get("/admin/jobs").json()["items"]}
        assert owners == {mine: user.me, match_id: user.me, anonymous: None}
        assert check(client.get(f"/admin/jobs/{mine}"), "job_detail")["owner"] == user.me
        people = check(client.get("/admin/users"), "users")["users"]
        assert [u["job_count"] for u in people] == [0, 2]

    same_everywhere()
    assert "owner" not in user.get(f"/jobs/{mine}").json()  # the public page names nobody
    main._runner.pool.shutdown()  # so everything is saved
    restart(monkeypatch)
    same_everywhere()
    assert client.delete(f"/admin/jobs/{mine}").status_code == 204
    assert user.get("/account/jobs").json()["items"] == []


def test_a_login_that_ended_still_sends_jobs(user, client):
    user.post("/auth/logout")
    user.cookies.set("offbeat_session", "not a session")
    job_id = upload(user).json()["id"]
    assert len(wait_done(user, job_id)["clips"]) == 10
    assert client.get(f"/admin/jobs/{job_id}").json()["owner"] is None


def test_jobs_work_while_the_database_is_down(user, monkeypatch):
    def down():
        raise accounts.no_database()

    monkeypatch.setattr(main, "admin_accounts", down)
    fails(user.get("/account"), 503, "not_ready")
    assert len(wait_done(user, upload(user).json()["id"])["clips"]) == 10


def test_a_user_gets_nothing_from_the_dashboard(user):
    for route in admin_routes.dashboard.routes:
        for method in route.methods:
            fails(user.request(method, route.path), 403, "not_admin")
