"""Who may make a clip job or a brand match, and who may open one: contracts/api.md, section 1.

Making one needs a login. That is checked before the body of the request is read, so a refused
upload is never stored, not even in a temporary file.
"""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Callable

from fastapi import Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.routing import APIRoute

from .accounts import AdminError
from .auth_routes import COOKIE, backend, set_cookie

MAX_ACTIVE = 2  # queued or running jobs and matches of one user

_lock = threading.Lock()
_uploading: Counter[str] = Counter()  # user id -> requests that may still become a job


def enter(request: Request) -> tuple[dict, bool]:
    """The user of a request that makes a job, or why it is refused. `leave` must follow."""
    server = backend(request)
    user, renewed = server.accounts.session_user(request.cookies.get(COOKIE))
    with _lock:
        if user["role"] != "admin":
            if server.jobs.active(user["id"]) + _uploading[user["id"]] >= MAX_ACTIVE:
                error = f"You already have {MAX_ACTIVE} jobs running. Wait for one to finish."
                raise AdminError(429, "too_many_jobs", error)
        _uploading[user["id"]] += 1
    return user, renewed


def leave(user: dict) -> None:
    with _lock:
        _uploading[user["id"]] -= 1
        if not _uploading[user["id"]]:
            del _uploading[user["id"]]


class NeedsLogin(APIRoute):
    """A route that makes a job. `maker` says who for."""

    def get_route_handler(self) -> Callable:
        answer = super().get_route_handler()

        async def handler(request: Request) -> Response:
            user, renewed = await run_in_threadpool(enter, request)
            try:
                request.state.maker = {"id": user["id"], "email": user["email"]}
                response = await answer(request)
            finally:
                leave(user)
            if renewed:
                set_cookie(request, response, request.cookies[COOKIE])
            return response

        return handler


def maker(request: Request) -> dict:
    return request.state.maker


def not_found(what: str) -> AdminError:
    return AdminError(404, "not_found", f"There is no such {what}.")


def check_reader(request: Request, owner: dict | None, what: str) -> None:
    """Only the owner and admins may open a job. For anyone else it does not exist, with the
    same answer as an unknown id. A job from before accounts has no owner and is open."""
    if owner is None:
        return
    token = request.cookies.get(COOKIE)
    if not token:
        raise not_found(what)
    try:
        server = request.app.state.admin_backend()
        # not renewed: these answers do not all carry a new cookie
        user, _ = server.accounts.session_user(token, renew=False)
    except AdminError as e:
        if e.code == "not_ready":
            raise
        raise not_found(what) from None
    if user["id"] != owner["id"] and user["role"] != "admin":
        raise not_found(what)
