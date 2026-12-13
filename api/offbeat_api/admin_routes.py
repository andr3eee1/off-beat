"""/admin/* from contracts/api.md, only for admins."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from typing import Literal

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel

from . import joboutput
from .accounts import AdminError
from .auth_routes import (
    Address,
    Admin,
    Email,
    Server,
    Token,
    bad_cursor,
    newest_first,
    page_size,
    require_admin,
)
from .jobstore import ENDED
from .pipeline import REPO_ROOT
from .streaming import stream_media

PING_EVERY = 15.0  # seconds
JOB_STATUSES = json.loads(
    (REPO_ROOT / "contracts" / "admin.schema.json").read_text(encoding="utf-8")
)["$defs"]["job"]["properties"]["status"]["enum"]


class UserChange(BaseModel):
    disabled: bool | None = None
    role: Literal["user", "admin"] | None = None


class NewInvite(BaseModel):
    email: Email | None = None


dashboard = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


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
            return server.accounts.session_user(token)[0]["role"] == "admin"
        except AdminError:
            return False

    headers = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
    stream = events(server.jobs, still_allowed)
    return StreamingResponse(stream, media_type="text/event-stream", headers=headers)


@dashboard.get("/jobs")
def get_jobs(
    server: Server, status: str = "", q: str = "", limit: str = "50", cursor: str = ""
) -> dict:
    size = page_size(limit)
    if status and status not in ("running", *JOB_STATUSES):
        raise AdminError(422, "invalid_input", "There is no such status.")
    jobs = server.jobs.all()
    if status == "running":
        jobs = [j for j in jobs if j["status"] not in ("queued", *ENDED)]
    elif status:
        jobs = [j for j in jobs if j["status"] == status]
    words = q.strip().casefold()
    fields = ("artist_name", "track_title", "id")
    jobs = [j for j in jobs if any(words in (j[f] or "").casefold() for f in fields)]
    return newest_first(jobs, size, cursor)


@dashboard.get("/jobs/{job_id}")
def get_job(job_id: str, server: Server) -> dict:
    return server.jobs.detail(job_id)


@dashboard.get("/jobs/{job_id}/output")
def get_outputs(job_id: str, server: Server) -> dict:
    return {"files": joboutput.describe(server.jobs.outputs(job_id))}


@dashboard.api_route("/jobs/{job_id}/output/{name:path}", methods=["GET", "HEAD"])
def get_output(
    job_id: str, name: str, request: Request, server: Server, tail: str = ""
) -> Response:
    output = next((o for o in server.jobs.outputs(job_id) if o.name == name), None)
    if output is None:
        raise AdminError(404, "not_found", "This job has no such file.")
    if tail and not (tail.isdecimal() and 1 <= int(tail[:9]) and len(tail) < 9):
        raise AdminError(422, "invalid_input", "tail must be a number of lines, from 1.")
    try:
        if output.kind == "media":
            return stream_media(request, output.path, output.media_type)
        text = joboutput.read_text(output.path, int(tail) if tail else None)
    except OSError:  # deleted meanwhile
        raise AdminError(404, "not_found", "This job has no such file.") from None
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    return PlainTextResponse(text, headers=headers)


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
def get_users(server: Server, role: Literal["user", "admin"] | None = None) -> dict:
    counts = server.jobs.job_counts()
    people = server.accounts.list_users(role)
    return {"users": [{**u, "job_count": counts.get(u["id"], 0)} for u in people]}


@dashboard.patch("/users/{user_id}")
def change_user(user_id: str, body: UserChange, server: Server, user: Admin, ip: Address) -> dict:
    if body.disabled is None and body.role is None:
        raise AdminError(422, "invalid_input", "Send disabled, role or both.")
    changed = server.accounts.change_user(user_id, user, ip, body.disabled, body.role or "")
    return {"user": changed}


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
