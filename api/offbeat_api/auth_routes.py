"""/auth/* from contracts/api.md, and what the routes of the accounts and the dashboard share.

The same routes serve the mock and the real server: `app.state.admin_backend()` (main.py)
says whose accounts and jobs they work on.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Cookie, Depends, Request, Response
from pydantic import BaseModel, Field

from .accounts import MAX_PASSWORD, MIN_PASSWORD, WEEK, Accounts, AdminError

COOKIE = "offbeat_session"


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


def require_user(request: Request, response: Response, server: Server, token: Token = None) -> dict:
    user, renewed = server.accounts.session_user(token)
    if renewed:
        set_cookie(request, response, token)
    return user


User = Annotated[dict, Depends(require_user)]


def require_admin(user: User) -> dict:
    if user["role"] != "admin":
        raise AdminError(403, "not_admin", "Only an admin can do this.")
    return user


Admin = Annotated[dict, Depends(require_admin)]
Email = Annotated[str, Field(pattern=r"^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$", max_length=254)]
Name = Annotated[str, Field(pattern=r"\S", max_length=100)]
NewPassword = Annotated[str, Field(min_length=MIN_PASSWORD, max_length=MAX_PASSWORD)]


def page_size(limit: str) -> int:
    if not limit.isdecimal() or not 1 <= int(limit) <= 200:
        raise AdminError(422, "invalid_input", "limit must be a number from 1 to 200.")
    return int(limit)


def bad_cursor() -> AdminError:
    return AdminError(422, "invalid_input", "cursor is not valid.")


def newest_first(jobs: list[dict], size: int, cursor: str) -> dict:
    """A page of jobs, and the cursor of the next one."""

    def key(job: dict) -> tuple[str, str]:
        return job["created_at"], job["id"]

    if cursor and "~" not in cursor:
        raise bad_cursor()
    jobs = sorted(jobs, key=key, reverse=True)
    if cursor:  # the last job of the page before, so new or deleted ones do not move this one
        jobs = [j for j in jobs if key(j) < tuple(cursor.split("~", 1))]
    more = len(jobs) > size
    return {"items": jobs[:size], "next_cursor": "~".join(key(jobs[size - 1])) if more else None}


class Login(BaseModel):
    email: Email
    password: str = Field(max_length=MAX_PASSWORD)


class Register(BaseModel):
    email: Email
    password: NewPassword
    name: Name
    invite_code: str | None = Field(None, max_length=200)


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
def me(user: User) -> dict:
    return {"user": user}
