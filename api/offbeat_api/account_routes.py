"""/account/* from contracts/api.md: what a logged-in user sees and changes of their own."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .accounts import MAX_PASSWORD
from .auth_routes import Address, Name, NewPassword, Server, Token, User, newest_first, page_size

account = APIRouter(prefix="/account")


class AccountChange(BaseModel):
    name: Name


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=MAX_PASSWORD)
    new_password: NewPassword


@account.get("")
def get_account(user: User) -> dict:
    return {"user": user}


@account.patch("")
def change_account(body: AccountChange, server: Server, user: User) -> dict:
    return {"user": server.accounts.rename(user["id"], body.name)}


@account.post("/password", status_code=204)
def change_password(
    body: PasswordChange, server: Server, user: User, ip: Address, token: Token = None
) -> None:
    server.accounts.change_password(user["id"], body.current_password, body.new_password, token, ip)


@account.get("/jobs")
def my_jobs(server: Server, user: User, limit: str = "50", cursor: str = "") -> dict:
    return newest_first(server.jobs.clip_jobs_of(user["id"]), page_size(limit), cursor)


@account.get("/matches")
def my_matches(server: Server, user: User, limit: str = "50", cursor: str = "") -> dict:
    return newest_first(server.jobs.matches_of(user["id"]), page_size(limit), cursor)
