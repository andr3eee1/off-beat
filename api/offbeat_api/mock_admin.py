"""Mock of the admin area: /auth/* and /admin/* from contracts/api.md, kept in memory.

It starts from contracts/mocks/admin_*.mock.json, with the times moved so they end now.
Three made-up jobs go through the queue one after the other, again and again, so the
dashboard always has something to show. Only for OFFBEAT_PIPELINE=mock: the password below
is public.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import threading
import time
from collections.abc import AsyncIterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Cookie, Depends, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import mock

PASSWORD = "mock-password"
COOKIE = "offbeat_session"
WEEK = timedelta(days=7)
MOCKS_WRITTEN = datetime(2026, 12, 13, 12, tzinfo=UTC)  # "now" in the mock files
TRIES, TRIES_WINDOW = 5, 15 * 60
CANCELLED = "Cancelled by an admin."

QUEUED_SEC = mock.TIMELINE[0][1]
RUN_SEC = mock.TIMELINE[-1][1] - QUEUED_SEC
STAGES = ("analysis", "render", "copy")
ENDED = ("done", "failed")
STREAM_EVERY, PING_EVERY = 0.5, 15.0  # seconds


class AdminError(Exception):
    def __init__(self, status: int, code: str, error: str, headers: dict | None = None) -> None:
        super().__init__(error)
        self.status, self.code, self.error, self.headers = status, code, error, headers


def now() -> datetime:
    """Clock of the mock; tests replace it."""
    return datetime.now(UTC)


def iso(t: datetime) -> str:
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse(t: str) -> datetime:
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def load(name: str, shift: timedelta) -> dict:
    """A contract mock, with its times moved by `shift`."""

    def move(value):
        if isinstance(value, dict):
            return {
                k: iso(parse(v) + shift) if v and (k == "at" or k.endswith("_at")) else move(v)
                for k, v in value.items()
            }
        return [move(v) for v in value] if isinstance(value, list) else value

    path = mock.REPO_ROOT / "contracts" / "mocks" / f"admin_{name}.mock.json"
    return move(json.loads(path.read_text(encoding="utf-8")))


class MockAdmin:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.started = now()
        shift = self.started - MOCKS_WRITTEN
        self.users: list[dict] = load("users", shift)["users"]
        self.passwords = {u["id"]: PASSWORD for u in self.users}
        self.invites: list[dict] = load("invites", shift)["invites"]
        self.audit: list[dict] = load("audit", shift)["items"]
        self.stats: dict = load("stats", shift)
        self.logs: dict = load("job_detail", shift)["log_tail"]
        self.jobs: list[dict] = load("jobs", shift)["items"]
        self.sessions: dict[str, tuple[str, datetime]] = {}
        self.failed: dict[tuple, list[datetime]] = {}

        queue = load("queue", shift)
        self.max_jobs: int = queue["max_jobs"]
        demo = queue["running"] + queue["queued"]
        self.demo = {j["id"] for j in demo}
        self.jobs += demo
        self.start_over(demo, self.started)

    # -- jobs --------------------------------------------------------------------------

    def start_over(self, demo: list[dict], at: datetime) -> None:
        for i, job in enumerate(demo):
            added = at + timedelta(milliseconds=i)
            job.update(created_at=iso(added), attempt=1)
            self.enqueue(job, added)

    def enqueue(self, job: dict, at: datetime) -> None:
        job.update(status="queued", progress=0, error=None, started_at=None, finished_at=None)
        job.update(duration_sec=None, stage_sec=dict.fromkeys(STAGES), clip_count=0)
        job["queued_at"] = at

    def running(self) -> list[dict]:
        return [j for j in self.jobs if j["status"] not in ("queued", *ENDED)]

    def queued(self) -> list[dict]:
        waiting = [j for j in self.jobs if j["status"] == "queued"]
        return sorted(waiting, key=lambda j: j["queued_at"])

    def advance(self) -> None:
        """Bring the jobs up to date: one runs at a time, the next starts when it ends."""
        t = now()
        free_at = None
        while True:
            for job in self.running():
                self.progress(job, t)
                if job["finished_at"]:
                    free_at = parse(job["finished_at"])
            if self.running():
                return
            if not self.queued():
                # a cancelled one stays cancelled until someone retries it
                demo = [j for j in self.jobs if j["id"] in self.demo and j["status"] == "done"]
                self.start_over(demo, t)
                free_at = None
            waiting = self.queued()
            if not waiting:
                return
            start = max(filter(None, (waiting[0]["queued_at"], free_at)))
            waiting[0].update(status="analyzing", started_at=iso(start))

    def progress(self, job: dict, t: datetime) -> None:
        """Set how far a running job is, on the timeline of the mock clip jobs."""
        start = parse(job["started_at"])
        ran = max(0.01, (t - start).total_seconds())  # at 0 it would still count as queued
        state = mock.job_status(mock.MockJob(job["id"], mock.now() - QUEUED_SEC - ran))
        job.update(status=state["status"], progress=state["progress"])
        if state["status"] == "done":
            ran = RUN_SEC
            job["finished_at"] = iso(start + timedelta(seconds=ran))
            job["clip_count"] = len(state["clips"])
        job["duration_sec"] = round(ran, 1)
        ends = [end - QUEUED_SEC for _, end, _, _ in mock.TIMELINE]
        for stage, low, high in zip(STAGES, ends[:-1], ends[1:], strict=True):
            job["stage_sec"][stage] = round(min(ran, high) - low, 1) if ran > low else None

    def job(self, job_id: str) -> dict:
        self.advance()
        job = next((j for j in self.jobs if j["id"] == job_id), None)
        if job is None:
            raise AdminError(404, "not_found", "There is no such job.")
        return job

    def queue(self) -> dict:
        with self.lock:
            self.advance()
            running, queued = ([public(j) for j in js] for js in (self.running(), self.queued()))
            return {"max_jobs": self.max_jobs, "running": running, "queued": queued}

    def snapshot(self) -> list[dict]:
        """Every job: the running ones, the queue, then the rest."""
        with self.lock:
            queue = self.queue()
            ended = [public(j) for j in self.jobs if j["status"] in ENDED]
            return queue["running"] + queue["queued"] + ended

    # -- people ------------------------------------------------------------------------

    def log(self, request: Request, email: str | None, action: str, target=None) -> None:
        entry = {"at": iso(now()), "user_email": email, "action": action, "target": target}
        self.audit.insert(0, {**entry, "ip": address(request)})

    def open_session(self, user: dict) -> str:
        token = secrets.token_urlsafe(32)
        self.sessions[token] = (user["id"], now() + WEEK)
        user["last_login_at"] = iso(now())
        return token

    def user_of(self, token: str | None) -> dict:
        user_id, expires = self.sessions.get(token or "", (None, now()))
        user = next((u for u in self.users if u["id"] == user_id), None)
        if user is None or expires <= now():
            raise AdminError(401, "no_session", "Log in to continue.")
        if user["disabled"]:
            raise AdminError(403, "account_disabled", "This account is disabled.")
        return user

    def open_invites(self) -> list[dict]:
        return [i for i in self.invites if parse(i["expires_at"]) > now()]


def public(job: dict) -> dict:
    return deepcopy({k: v for k, v in job.items() if k != "queued_at"})


def address(request: Request) -> str | None:
    return request.client.host if request.client else None


def page(items: list[dict], limit: str, cursor: str) -> dict:
    if not limit.isdecimal() or not 1 <= int(limit) <= 200:
        raise AdminError(422, "invalid_input", "limit must be a number from 1 to 200.")
    if cursor and not cursor.isdecimal():
        raise AdminError(422, "invalid_input", "cursor is not valid.")
    # counted from the oldest, so new entries do not move the next page
    end = min(int(cursor), len(items)) if cursor else len(items)
    start = len(items) - end
    left = end - int(limit)
    return {
        "items": items[start : start + int(limit)],
        "next_cursor": str(left) if left > 0 else None,
    }


# -- requests ----------------------------------------------------------------------------

_state: MockAdmin | None = None
_state_lock = threading.Lock()


def state(request: Request) -> MockAdmin:
    """The mock's state, for mock mode only. Refuses changes sent from another site."""
    from .main import use_mock

    if not use_mock():
        raise AdminError(501, "not_ready", "The admin area is not ready yet.")
    origin = request.headers.get("origin")
    if origin and request.method not in ("GET", "HEAD"):
        hosts = (request.headers.get("host"), request.headers.get("x-forwarded-host"))
        if urlsplit(origin).netloc not in hosts:
            raise AdminError(403, "bad_origin", "This request came from another site.")
    global _state
    with _state_lock:
        if _state is None:
            _state = MockAdmin()
        return _state


State = Annotated[MockAdmin, Depends(state)]


def admin(state: State, offbeat_session: Annotated[str | None, Cookie()] = None) -> dict:
    with state.lock:
        return state.user_of(offbeat_session)


Admin = Annotated[dict, Depends(admin)]

Email = Annotated[str, Field(pattern=r"^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$", max_length=254)]


class Login(BaseModel):
    email: Email
    password: str = Field(max_length=200)


class Register(BaseModel):
    email: Email
    password: str = Field(min_length=10, max_length=200)
    name: str = Field(pattern=r"\S", max_length=100)
    invite_code: str


class UserChange(BaseModel):
    disabled: bool


class NewInvite(BaseModel):
    email: Email | None = None


def tidy(email: str) -> str:
    return email.strip().lower()


def set_cookie(request: Request, response: Response, token: str) -> None:
    https = "https" in (request.url.scheme, request.headers.get("x-forwarded-proto"))
    age = int(WEEK.total_seconds())
    response.set_cookie(COOKIE, token, max_age=age, httponly=True, samesite="lax", secure=https)


auth = APIRouter(prefix="/auth")


@auth.post("/register", status_code=201)
def register(body: Register, request: Request, response: Response, state: State) -> dict:
    email = tidy(body.email)
    with state.lock:
        code = body.invite_code.strip()
        invite = next((i for i in state.open_invites() if i["code"] == code), None)
        if invite is None or invite["email"] not in (None, email):
            raise AdminError(403, "invalid_invite", "This invite does not work. Ask for a new one.")
        if any(u["email"] == email for u in state.users):
            raise AdminError(409, "email_taken", "There is already an account with this email.")
        state.invites.remove(invite)
        user = {"id": f"user_{secrets.token_hex(6)}", "email": email, "name": body.name.strip()}
        user |= {"role": "admin", "created_at": iso(now()), "disabled": False}
        state.users.append(user)
        state.passwords[user["id"]] = body.password
        set_cookie(request, response, state.open_session(user))
        state.log(request, email, "register")
        return {"user": dict(user)}


@auth.post("/login")
def login(body: Login, request: Request, response: Response, state: State) -> dict:
    email = tidy(body.email)
    with state.lock:
        who = (address(request), email)
        ago = TRIES_WINDOW
        recent = [t for t in state.failed.get(who, []) if (now() - t).total_seconds() < ago]
        state.failed[who] = recent
        if len(recent) >= TRIES:
            wait = TRIES_WINDOW - int((now() - recent[0]).total_seconds())
            error = "Too many failed logins. Try again later."
            raise AdminError(429, "too_many_tries", error, {"Retry-After": str(wait)})
        user = next((u for u in state.users if u["email"] == email), None)
        if user is None or state.passwords[user["id"]] != body.password:
            recent.append(now())
            state.log(request, email, "login_failed")
            raise AdminError(401, "wrong_login", "Wrong email or password.")
        if user["disabled"]:
            raise AdminError(403, "account_disabled", "This account is disabled.")
        state.failed.pop(who)
        set_cookie(request, response, state.open_session(user))
        state.log(request, email, "login")
        return {"user": dict(user)}


@auth.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    state: State,
    offbeat_session: Annotated[str | None, Cookie()] = None,
) -> None:
    with state.lock:
        user_id, _ = state.sessions.pop(offbeat_session or "", (None, None))
        user = next((u for u in state.users if u["id"] == user_id), None)
        if user:
            state.log(request, user["email"], "logout")
    response.delete_cookie(COOKIE)


@auth.get("/me")
def me(user: Admin) -> dict:
    return {"user": dict(user)}


dashboard = APIRouter(prefix="/admin", dependencies=[Depends(admin)])


@dashboard.get("/queue")
def get_queue(state: State) -> dict:
    return state.queue()


async def events(state: MockAdmin) -> AsyncIterator[str]:
    """The queue as Server-Sent Events: who is in it now, then every change."""
    seen: dict[str, tuple] = {}
    first = True
    pinged = time.monotonic()
    while True:
        for job in state.snapshot():
            key = (job["status"], job["progress"], job["attempt"])
            if seen.get(job["id"]) != key and not (first and job["status"] in ENDED):
                yield f"event: job\ndata: {json.dumps(job)}\n\n"
            seen[job["id"]] = key
        first = False
        if time.monotonic() - pinged >= PING_EVERY:
            pinged = time.monotonic()
            yield "event: ping\ndata: {}\n\n"
        await asyncio.sleep(STREAM_EVERY)


@dashboard.get("/queue/stream")
def stream_queue(state: State) -> StreamingResponse:
    headers = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
    return StreamingResponse(events(state), media_type="text/event-stream", headers=headers)


JOB_STATUSES = json.loads(
    (mock.REPO_ROOT / "contracts" / "admin.schema.json").read_text(encoding="utf-8")
)["$defs"]["job"]["properties"]["status"]["enum"]


@dashboard.get("/jobs")
def get_jobs(
    state: State, status: str = "", q: str = "", limit: str = "50", cursor: str = ""
) -> dict:
    if status and status not in ("running", *JOB_STATUSES):
        raise AdminError(422, "invalid_input", "There is no such status.")
    jobs = sorted(state.snapshot(), key=lambda j: (j["created_at"], j["id"]), reverse=True)
    if status == "running":
        jobs = [j for j in jobs if j["status"] not in ("queued", *ENDED)]
    elif status:
        jobs = [j for j in jobs if j["status"] == status]
    words = q.strip().casefold()
    fields = ("artist_name", "track_title", "id")
    jobs = [j for j in jobs if any(words in (j[f] or "").casefold() for f in fields)]
    return page(jobs, limit, cursor)


@dashboard.get("/jobs/{job_id}")
def get_job(job_id: str, state: State) -> dict:
    with state.lock:
        job = public(state.job(job_id))
    clips = mock.done_status(job_id)["clips"][: job["clip_count"]]
    has_logs = job["started_at"] and job["kind"] == "clips"
    return {
        **job,
        "clips": clips,
        "log_tail": state.logs if has_logs else {"audio": [], "render": []},
    }


@dashboard.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, request: Request, state: State, user: Admin) -> dict:
    with state.lock:
        job = state.job(job_id)
        if job["status"] in ENDED:
            raise AdminError(409, "wrong_state", "This job has already ended.")
        job.update(status="failed", error=CANCELLED, finished_at=iso(now()))
        state.log(request, user["email"], "job_cancelled", job_id)
        return public(job)


@dashboard.post("/jobs/{job_id}/retry")
def retry_job(job_id: str, request: Request, state: State, user: Admin) -> dict:
    with state.lock:
        job = state.job(job_id)
        if job["status"] != "failed":
            raise AdminError(409, "wrong_state", "Only a failed job can be tried again.")
        job["attempt"] += 1
        state.enqueue(job, now())
        state.log(request, user["email"], "job_retried", job_id)
        return public(job)


@dashboard.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str, request: Request, state: State, user: Admin) -> None:
    with state.lock:
        job = state.job(job_id)
        if job in state.running():
            raise AdminError(409, "wrong_state", "This job is running: cancel it first.")
        state.jobs.remove(job)
        state.log(request, user["email"], "job_deleted", job_id)


@dashboard.get("/stats")
def get_stats(state: State) -> dict:
    uptime = int((now() - state.started).total_seconds())
    return {**state.stats, "queue_length": len(state.queue()["queued"]), "uptime_sec": uptime}


@dashboard.get("/users")
def get_users(state: State) -> dict:
    with state.lock:
        return {"users": deepcopy(state.users)}


@dashboard.patch("/users/{user_id}")
def change_user(
    user_id: str, body: UserChange, request: Request, state: State, user: Admin
) -> dict:
    with state.lock:
        other = next((u for u in state.users if u["id"] == user_id), None)
        if other is None:
            raise AdminError(404, "not_found", "There is no such user.")
        if other is user:
            raise AdminError(409, "own_account", "You cannot disable your own account.")
        if other["disabled"] != body.disabled:
            other["disabled"] = body.disabled
            action = "user_disabled" if body.disabled else "user_enabled"
            state.log(request, user["email"], action, other["email"])
        return {"user": dict(other)}


@dashboard.get("/invites")
def get_invites(state: State) -> dict:
    with state.lock:
        return {"invites": deepcopy(state.open_invites())}


@dashboard.post("/invites", status_code=201)
def create_invite(
    request: Request, state: State, user: Admin, body: NewInvite | None = None
) -> dict:
    email = tidy(body.email) if body and body.email else None
    invite = {"code": secrets.token_urlsafe(12), "email": email, "created_by": user["email"]}
    invite |= {"created_at": iso(now()), "expires_at": iso(now() + WEEK)}
    with state.lock:
        state.invites.insert(0, invite)
        state.log(request, user["email"], "invite_created", invite["code"])
    return invite


@dashboard.delete("/invites/{code}", status_code=204)
def revoke_invite(code: str, request: Request, state: State, user: Admin) -> None:
    with state.lock:
        invite = next((i for i in state.open_invites() if i["code"] == code), None)
        if invite is None:
            raise AdminError(404, "not_found", "There is no such invite.")
        state.invites.remove(invite)
        state.log(request, user["email"], "invite_revoked", code)


@dashboard.get("/audit")
def get_audit(state: State, limit: str = "50", cursor: str = "") -> dict:
    with state.lock:
        return page(deepcopy(state.audit), limit, cursor)
