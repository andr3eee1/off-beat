"""/auth/* and /admin/* from contracts/api.md.

The same routes serve the mock and the real server: `app.state.admin_backend()` (main.py)
says whose accounts and jobs they work on.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Cookie, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .accounts import MAX_PASSWORD, MIN_PASSWORD, WEEK, Accounts, AdminError
from .jobstore import ENDED
from .pipeline import REPO_ROOT

COOKIE = "offbeat_session"
PING_EVERY = 15.0  # seconds
JOB_STATUSES = json.loads(
    (REPO_ROOT / "contracts" / "admin.schema.json").read_text(encoding="utf-8")
)["$defs"]["job"]["properties"]["status"]["enum"]


@dataclass
class Backend:
    accounts: Accounts
    jobs: object  # AdminJobs or MockJobs


def backend(request: Request) -> Backend:
    """Refuses changes sent from another site before anything else."""
    origin = request.headers.get("origin")
    if origin and request.method not in ("GET", "HEAD"):
        hosts = (request.headers.get("host"), request.headers.get("x-forwarded-host"))
        if urlsplit(origin).netloc not in hosts:
            raise AdminError(403, "bad_origin", "This request came from another site.")
    return request.app.state.admin_backend()


Server = Annotated[Backend, Depends(backend)]
Token = Annotated[str | None, Cookie(alias=COOKIE)]


def address(request: Request) -> str | None:
    return request.client.host if request.client else None


Address = Annotated[str | None, Depends(address)]


def set_cookie(request: Request, response: Response, token: str) -> None:
    https = "https" in (request.url.scheme, request.headers.get("x-forwarded-proto"))
    age = int(WEEK.total_seconds())
    response.set_cookie(COOKIE, token, max_age=age, httponly=True, samesite="lax", secure=https)


def admin(request: Request, response: Response, server: Server, token: Token = None) -> dict:
    user, renewed = server.accounts.session_user(token)
    if renewed:
        set_cookie(request, response, token)
    return user


Admin = Annotated[dict, Depends(admin)]
Email = Annotated[str, Field(pattern=r"^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$", max_length=254)]


class Login(BaseModel):
    email: Email
    password: str = Field(max_length=MAX_PASSWORD)


class Register(BaseModel):
    email: Email
    password: str = Field(min_length=MIN_PASSWORD, max_length=MAX_PASSWORD)
    name: str = Field(pattern=r"\S", max_length=100)
    invite_code: str = Field(max_length=200)


class UserChange(BaseModel):
    disabled: bool


class NewInvite(BaseModel):
    email: Email | None = None


# -- login -------------------------------------------------------------------------------

auth = APIRouter(prefix="/auth")


@auth.post("/register", status_code=201)
def register(
    body: Register, request: Request, response: Response, server: Server, ip: Address
) -> dict:
    user, token = server.accounts.register(
        body.email, body.password, body.name, body.invite_code, ip
    )
    set_cookie(request, response, token)
    return {"user": user}


@auth.post("/login")
def login(body: Login, request: Request, response: Response, server: Server, ip: Address) -> dict:
    user, token = server.accounts.login(body.email, body.password, ip)
    set_cookie(request, response, token)
    return {"user": user}


@auth.post("/logout", status_code=204)
def logout(response: Response, server: Server, ip: Address, token: Token = None) -> None:
    server.accounts.logout(token, ip)
    response.delete_cookie(COOKIE)


@auth.get("/me")
def me(user: Admin) -> dict:
    return {"user": user}


# -- dashboard ---------------------------------------------------------------------------

dashboard = APIRouter(prefix="/admin", dependencies=[Depends(admin)])


@dashboard.get("/queue")
def get_queue(server: Server) -> dict:
    return server.jobs.queue()


async def events(jobs, still_allowed: Callable[[], bool]) -> AsyncIterator[str]:
    """The queue as Server-Sent Events: who is in it now, then every change."""
    async for job in jobs.watch(PING_EVERY):
        if job is not None:
            yield f"event: job\ndata: {json.dumps(job)}\n\n"
        elif await run_in_threadpool(still_allowed):
            yield "event: ping\ndata: {}\n\n"
        else:
            return


@dashboard.get("/queue/stream")
def stream_queue(server: Server, token: Token = None) -> StreamingResponse:
    def still_allowed() -> bool:
        try:
            server.accounts.session_user(token)
        except AdminError:
            return False
        return True

    headers = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
    stream = events(server.jobs, still_allowed)
    return StreamingResponse(stream, media_type="text/event-stream", headers=headers)


def page_size(limit: str) -> int:
    if not limit.isdecimal() or not 1 <= int(limit) <= 200:
        raise AdminError(422, "invalid_input", "limit must be a number from 1 to 200.")
    return int(limit)


def bad_cursor() -> AdminError:
    return AdminError(422, "invalid_input", "cursor is not valid.")


@dashboard.get("/jobs")
def get_jobs(
    server: Server, status: str = "", q: str = "", limit: str = "50", cursor: str = ""
) -> dict:
    size = page_size(limit)
    if status and status not in ("running", *JOB_STATUSES):
        raise AdminError(422, "invalid_input", "There is no such status.")
    if cursor and "~" not in cursor:
        raise bad_cursor()

    def key(job: dict) -> tuple[str, str]:
        return job["created_at"], job["id"]

    jobs = sorted(server.jobs.all(), key=key, reverse=True)
    if cursor:  # the last job of the page before, so new or deleted ones do not move this one
        jobs = [j for j in jobs if key(j) < tuple(cursor.split("~", 1))]
    if status == "running":
        jobs = [j for j in jobs if j["status"] not in ("queued", *ENDED)]
    elif status:
        jobs = [j for j in jobs if j["status"] == status]
    words = q.strip().casefold()
    fields = ("artist_name", "track_title", "id")
    jobs = [j for j in jobs if any(words in (j[f] or "").casefold() for f in fields)]
    more = len(jobs) > size
    return {"items": jobs[:size], "next_cursor": "~".join(key(jobs[size - 1])) if more else None}


@dashboard.get("/jobs/{job_id}")
def get_job(job_id: str, server: Server) -> dict:
    return server.jobs.detail(job_id)


@dashboard.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, server: Server, user: Admin, ip: Address) -> dict:
    job = server.jobs.cancel(job_id)
    server.accounts.log_action(user, "job_cancelled", job_id, ip)
    return job


@dashboard.post("/jobs/{job_id}/retry")
def retry_job(job_id: str, server: Server, user: Admin, ip: Address) -> dict:
    job = server.jobs.retry(job_id)
    server.accounts.log_action(user, "job_retried", job_id, ip)
    return job


@dashboard.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str, server: Server, user: Admin, ip: Address) -> None:
    server.jobs.delete(job_id)
    server.accounts.log_action(user, "job_deleted", job_id, ip)


@dashboard.get("/stats")
def get_stats(server: Server) -> dict:
    return server.jobs.stats()


@dashboard.get("/users")
def get_users(server: Server) -> dict:
    return {"users": server.accounts.list_users()}


@dashboard.patch("/users/{user_id}")
def change_user(user_id: str, body: UserChange, server: Server, user: Admin, ip: Address) -> dict:
    return {"user": server.accounts.set_disabled(user_id, body.disabled, user, ip)}


@dashboard.get("/invites")
def get_invites(server: Server) -> dict:
    return {"invites": server.accounts.list_invites()}


@dashboard.post("/invites", status_code=201)
def create_invite(server: Server, user: Admin, ip: Address, body: NewInvite | None = None) -> dict:
    return server.accounts.create_invite(body.email if body else None, user, ip)


@dashboard.delete("/invites/{code}", status_code=204)
def revoke_invite(code: str, server: Server, user: Admin, ip: Address) -> None:
    server.accounts.revoke_invite(code, user, ip)


@dashboard.get("/audit")
def get_audit(server: Server, limit: str = "50", cursor: str = "") -> dict:
    size = page_size(limit)
    if cursor and not (cursor.isdecimal() and len(cursor) < 10):
        raise bad_cursor()
    return server.accounts.audit(size, int(cursor) if cursor else None)
