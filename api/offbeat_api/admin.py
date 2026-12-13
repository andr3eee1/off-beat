"""Accounts from the command line, on the server:

    uv run --directory api python -m offbeat_api.admin create-admin --email you@example.com
    uv run --directory api python -m offbeat_api.admin reset-password --email you@example.com
    uv run --directory api python -m offbeat_api.admin set-role --email you@example.com --role admin

The first two ask for the password. They use the same database as the API (DATABASE_URL in `.env`).
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from .accounts import MAX_PASSWORD, MIN_PASSWORD, Accounts, AdminError
from .copywriting import load_env
from .pipeline import REPO_ROOT


def ask_password() -> str:
    password = getpass.getpass("Password: ")
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise ValueError(f"the password must have {MIN_PASSWORD} to {MAX_PASSWORD} characters")
    if getpass.getpass("Again: ") != password:
        raise ValueError("the two passwords are not the same")
    return password


def use_env_file() -> None:
    """Find the same database as the API: STORAGE_DIR in .env is relative to the repo."""
    load_env()
    storage = Path(os.environ.get("STORAGE_DIR") or "storage")
    os.environ["STORAGE_DIR"] = str(REPO_ROOT / storage)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="offbeat_api.admin", description="Accounts")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-admin", help="add an admin, without an invite")
    create.add_argument("--email", required=True)
    create.add_argument("--name", help="shown in the dashboard (default: from the email)")
    reset = commands.add_parser("reset-password", help="set a new password and end the sessions")
    reset.add_argument("--email", required=True)
    role = commands.add_parser("set-role", help="make a user an admin, or a plain user again")
    role.add_argument("--email", required=True)
    role.add_argument("--role", required=True, choices=["admin", "user"])
    args = parser.parse_args(argv)

    use_env_file()
    try:
        if "@" not in args.email:
            raise ValueError("that is not an email")
        accounts = Accounts()
        if args.command == "set-role":
            user = accounts.set_role(args.email, args.role)
            print(f"{user['email']} has the role {user['role']} now")
            return 0
        password = ask_password()
        if args.command == "create-admin":
            name = args.name or args.email.split("@")[0]
            user = accounts.create_admin(args.email, name, password)
            print(f"{user['email']} can log in now")
        else:
            user = accounts.reset_password(args.email, password)
            print(f"new password set for {user['email']}")
    except (AdminError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except SQLAlchemyError as e:
        # not the whole message: it can have the address of the database
        print(f"error: the database does not answer ({type(e).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
