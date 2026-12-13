"""Admin accounts: users, sessions, invites and the audit log, in a database.

DATABASE_URL says which one (PostgreSQL on the server, see deploy/install-db.sh). Without
it, SQLite in STORAGE_DIR/offbeat.db. The tables are made and brought up to date when the
API starts. Passwords are kept only as argon2id hashes, session tokens only as sha256.

ADMIN_INVITE_CODE lets the first admin register, and nobody after that.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from sqlalchemy.engine import Connection, Row
from sqlalchemy.exc import IntegrityError, OperationalError

from . import pipeline

log = logging.getLogger(__name__)

WEEK = timedelta(days=7)
RENEW_AFTER = timedelta(hours=1)  # a used session is renewed at most this often
MIN_PASSWORD, MAX_PASSWORD = 10, 200
TRIES, TRIES_WINDOW = 5, timedelta(minutes=15)
DOWN_FOR = 5  # seconds without asking a database that did not answer
HASHES_AT_ONCE = 2  # argon2 is heavy on purpose: many logins must not take the whole server


class AdminError(Exception):
    """An error answer of /auth/* and /admin/*, see contracts/admin.schema.json."""

    def __init__(self, status: int, code: str, error: str, headers: dict | None = None) -> None:
        super().__init__(error)
        self.status, self.code, self.error, self.headers = status, code, error, headers


def now() -> datetime:
    """Clock of the accounts; tests replace it."""
    return datetime.now(UTC)


def iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def tidy(email: str) -> str:
    return email.strip().lower()


# -- tables ------------------------------------------------------------------------------


class UTCDateTime(sa.TypeDecorator):
    """Times with a timezone, also on SQLite, which forgets it."""

    impl = sa.DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return value.astimezone(UTC) if value else None

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


meta = sa.MetaData()
users = sa.Table(
    "users",
    meta,
    sa.Column("id", sa.String(40), primary_key=True),
    sa.Column("email", sa.String(254), nullable=False, unique=True),
    sa.Column("name", sa.String(100), nullable=False),
    sa.Column("password_hash", sa.String(255), nullable=False),
    sa.Column("role", sa.String(20), nullable=False),
    sa.Column("created_at", UTCDateTime, nullable=False),
    sa.Column("last_login_at", UTCDateTime),
    sa.Column("disabled", sa.Boolean, nullable=False),
)
sessions = sa.Table(
    "sessions",
    meta,
    sa.Column("token_sha256", sa.String(64), primary_key=True),
    sa.Column("user_id", sa.ForeignKey("users.id"), nullable=False, index=True),
    sa.Column("expires_at", UTCDateTime, nullable=False),
    # Ended by disabling the user. Kept, so the user is told why instead of "log in".
    sa.Column("ended", sa.Boolean, nullable=False),
)
invites = sa.Table(
    "invites",
    meta,
    sa.Column("code", sa.String(64), primary_key=True),
    sa.Column("email", sa.String(254)),
    sa.Column("created_by", sa.String(254), nullable=False),
    sa.Column("created_at", UTCDateTime, nullable=False),
    sa.Column("expires_at", UTCDateTime, nullable=False),
    sa.Column("used_at", UTCDateTime),
)
audit_log = sa.Table(
    "audit_log",
    meta,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("at", UTCDateTime, nullable=False),
    sa.Column("user_email", sa.String(254)),
    sa.Column("action", sa.String(40), nullable=False),
    sa.Column("target", sa.String(254)),
    sa.Column("ip", sa.String(64)),
)
schema_version = sa.Table(
    "schema_version", meta, sa.Column("version", sa.Integer, primary_key=True)
)

# Each one runs once, in order. Add new ones at the end, never change an old one.
MIGRATIONS = [
    lambda db: meta.create_all(db, tables=[users, sessions, invites, audit_log]),
]


def migrate(engine: sa.Engine) -> None:
    with engine.begin() as db:
        schema_version.create(db, checkfirst=True)
        done = db.scalar(sa.select(sa.func.max(schema_version.c.version))) or 0
        for version, step in enumerate(MIGRATIONS[done:], done + 1):
            step(db)
            db.execute(schema_version.insert().values(version=version))


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    storage = pipeline.storage_dir()
    storage.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{(storage / 'offbeat.db').as_posix()}"


def make_engine(url: str) -> sa.Engine:
    if url == "sqlite://":  # in memory: one connection, shared by every thread
        args = {"check_same_thread": False}
        return sa.create_engine(url, poolclass=sa.StaticPool, connect_args=args)
    if url.startswith("sqlite"):
        return sa.create_engine(url)
    args = {"connect_timeout": 3, "options": "-c statement_timeout=5000"}
    return sa.create_engine(url, pool_pre_ping=True, pool_timeout=5, connect_args=args)


# -- accounts ----------------------------------------------------------------------------


def user_json(user: Row) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "created_at": iso(user.created_at),
        "last_login_at": iso(user.last_login_at) if user.last_login_at else None,
        "disabled": user.disabled,
    }


def invite_json(invite: Row) -> dict:
    times = {"created_at": iso(invite.created_at), "expires_at": iso(invite.expires_at)}
    return {"code": invite.code, "email": invite.email, "created_by": invite.created_by, **times}


def sha256(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Accounts:
    def __init__(self, url: str | None = None, hasher: PasswordHasher | None = None) -> None:
        self.engine = make_engine(url or database_url())
        migrate(self.engine)
        self.hasher = hasher or PasswordHasher()
        self.hashing = threading.BoundedSemaphore(HASHES_AT_ONCE)
        self.no_one = self.hasher.hash(secrets.token_hex(16))  # checked when there is no user
        self.lock = threading.RLock()
        self.down_until = 0.0
        self.tries: dict[tuple[str | None, str], list[datetime]] = {}

    @contextmanager
    def tx(self) -> Iterator[Connection]:
        """One transaction at a time: SQLite needs it, and admins are few.

        While the database is down this fails fast, so waiting requests do not use up
        the threads that the public endpoints need."""
        with self.lock:
            if time.monotonic() < self.down_until:
                raise no_database()
            try:
                with self.engine.begin() as db:
                    yield db
            except OperationalError as e:
                self.down_until = time.monotonic() + DOWN_FOR
                log.error("the accounts database does not answer: %s", type(e.orig).__name__)
                raise no_database() from None

    # -- passwords -------------------------------------------------------------------

    @contextmanager
    def hash_slot(self) -> Iterator[None]:
        if not self.hashing.acquire(timeout=5):
            raise AdminError(429, "too_many_tries", "Too many logins at once. Try again.")
        try:
            yield
        finally:
            self.hashing.release()

    def hash(self, password: str) -> str:
        with self.hash_slot():
            return self.hasher.hash(password)

    def verify(self, hashed: str, password: str) -> bool:
        with self.hash_slot():
            try:
                return self.hasher.verify(hashed, password)
            except (Argon2Error, InvalidHashError):
                return False

    # -- registering -----------------------------------------------------------------

    def register(self, email: str, password: str, name: str, code: str, ip: str | None) -> tuple:
        """Create an admin with an invite. Returns the user and a session token."""
        email, code = tidy(email), code.strip()
        with self.tx() as db:  # no hashing for someone without a working invite
            self.check_invite(db, email, code)
        hashed = self.hash(password)
        with self.tx() as db:
            first = self.check_invite(db, email, code)
            if not first:
                used = invites.update().where(invites.c.code == code, invites.c.used_at.is_(None))
                if db.execute(used.values(used_at=now())).rowcount != 1:
                    raise bad_invite()
            user = self.add_user(db, email, name, hashed)
            token = self.open_session(db, user.id)
            self.log(db, email, "register", None, ip)
            return user_json(self.user(db, users.c.id == user.id)), token

    def check_invite(self, db: Connection, email: str, code: str) -> bool:
        """Raise unless the code works for this email. True for the first admin's code."""
        first_code = (os.environ.get("ADMIN_INVITE_CODE") or "").strip()
        first = bool(first_code) and hmac.compare_digest(first_code.encode(), code.encode())
        if first and db.scalar(sa.select(sa.func.count()).select_from(users)) == 0:
            return True
        invite = db.execute(self.open_invites().where(invites.c.code == code)).first()
        if invite is None or invite.email not in (None, email):
            raise bad_invite()
        if self.user(db, users.c.email == email):
            raise email_taken()
        return False

    def add_user(self, db: Connection, email: str, name: str, hashed: str) -> Row:
        user_id = f"user_{secrets.token_hex(6)}"
        values = {"email": email, "name": name.strip(), "password_hash": hashed}
        values |= {"role": "admin", "created_at": now(), "disabled": False}
        try:
            db.execute(users.insert().values(id=user_id, **values))
        except IntegrityError:
            raise email_taken() from None
        return self.user(db, users.c.id == user_id)

    def create_admin(self, email: str, name: str, password: str) -> dict:
        """For the command line: no invite needed."""
        hashed = self.hash(password)
        with self.tx() as db:
            user = self.add_user(db, tidy(email), name, hashed)
            self.log(db, user.email, "register", None, None)
            return user_json(user)

    def reset_password(self, email: str, password: str) -> dict:
        """For the command line. Also ends the user's sessions."""
        hashed = self.hash(password)
        with self.tx() as db:
            user = self.user(db, users.c.email == tidy(email))
            if user is None:
                raise AdminError(404, "not_found", "There is no such user.")
            db.execute(users.update().where(users.c.id == user.id).values(password_hash=hashed))
            db.execute(sessions.delete().where(sessions.c.user_id == user.id))
            self.log(db, user.email, "password_reset", user.email, None)
            return user_json(user)

    # -- sessions --------------------------------------------------------------------

    def login(self, email: str, password: str, ip: str | None) -> tuple:
        """Returns the user and a session token."""
        email = tidy(email)
        self.count_try(ip, email)
        with self.tx() as db:
            user = self.user(db, users.c.email == email)
        ok = self.verify(user.password_hash if user else self.no_one, password)
        if user is None or not ok:
            with self.tx() as db:
                self.log(db, email, "login_failed", None, ip)
            raise AdminError(401, "wrong_login", "Wrong email or password.")
        with self.lock:
            self.tries.pop((ip, email), None)
        with self.tx() as db:
            user = self.user(db, users.c.id == user.id)
            if user.disabled:
                raise disabled()
            token = self.open_session(db, user.id)
            self.log(db, email, "login", None, ip)
            return user_json(self.user(db, users.c.id == user.id)), token

    def count_try(self, ip: str | None, email: str) -> None:
        """Counted before the password is checked, so parallel guesses do not slip by."""
        with self.lock:
            since = now() - TRIES_WINDOW
            if len(self.tries) > 1000:
                self.tries = {k: v for k, v in self.tries.items() if v[-1] > since}
            recent = [t for t in self.tries.get((ip, email), []) if t > since]
            if len(recent) >= TRIES:
                wait = max(1, int((recent[0] - since).total_seconds()))
                error = "Too many failed logins. Try again later."
                raise AdminError(429, "too_many_tries", error, {"Retry-After": str(wait)})
            self.tries[(ip, email)] = [*recent, now()]

    def open_session(self, db: Connection, user_id: str) -> str:
        db.execute(sessions.delete().where(sessions.c.expires_at <= now()))
        token = secrets.token_urlsafe(32)
        values = {"user_id": user_id, "expires_at": now() + WEEK, "ended": False}
        db.execute(sessions.insert().values(token_sha256=sha256(token), **values))
        db.execute(users.update().where(users.c.id == user_id).values(last_login_at=now()))
        return token

    def session_user(self, token: str | None) -> tuple[dict, bool]:
        """Who a session belongs to, and whether it was renewed just now."""
        with self.tx() as db:
            mine = sessions.c.token_sha256 == sha256(token or "")
            session = db.execute(sa.select(sessions).where(mine)).first()
            if session is None or session.expires_at <= now():
                raise AdminError(401, "no_session", "Log in to continue.")
            user = self.user(db, users.c.id == session.user_id)
            if user.disabled:
                raise disabled()
            if session.ended:
                raise AdminError(401, "no_session", "Log in to continue.")
            renew = session.expires_at < now() + WEEK - RENEW_AFTER
            if renew:
                db.execute(sessions.update().where(mine).values(expires_at=now() + WEEK))
            return user_json(user), renew

    def logout(self, token: str | None, ip: str | None) -> None:
        with self.tx() as db:
            mine = sessions.c.token_sha256 == sha256(token or "")
            session = db.execute(sa.select(sessions).where(mine)).first()
            if session:
                user = self.user(db, users.c.id == session.user_id)
                db.execute(sessions.delete().where(mine))
                self.log(db, user.email, "logout", None, ip)

    # -- users -----------------------------------------------------------------------

    def user(self, db: Connection, where) -> Row | None:
        return db.execute(sa.select(users).where(where)).first()

    def list_users(self) -> list[dict]:
        with self.tx() as db:
            found = db.execute(sa.select(users).order_by(users.c.created_at, users.c.id))
            return [user_json(u) for u in found]

    def set_disabled(self, user_id: str, off: bool, admin: dict, ip: str | None) -> dict:
        with self.tx() as db:
            this = users.c.id == user_id
            user = self.user(db, this)
            if user is None:
                raise AdminError(404, "not_found", "There is no such user.")
            if user.id == admin["id"]:
                raise AdminError(409, "own_account", "You cannot disable your own account.")
            if user.disabled != off:
                db.execute(users.update().where(this).values(disabled=off))
                if off:
                    ended = sessions.update().where(sessions.c.user_id == user_id)
                    db.execute(ended.values(ended=True))
                action = "user_disabled" if off else "user_enabled"
                self.log(db, admin["email"], action, user.email, ip)
            return user_json(self.user(db, this))

    # -- invites ---------------------------------------------------------------------

    def open_invites(self) -> sa.Select:
        usable = (invites.c.used_at.is_(None), invites.c.expires_at > now())
        return sa.select(invites).where(*usable)

    def list_invites(self) -> list[dict]:
        with self.tx() as db:
            newest = self.open_invites().order_by(invites.c.created_at.desc(), invites.c.code)
            return [invite_json(i) for i in db.execute(newest)]

    def create_invite(self, email: str | None, admin: dict, ip: str | None) -> dict:
        code = secrets.token_urlsafe(12)
        values = {"email": tidy(email) if email else None, "created_by": admin["email"]}
        values |= {"created_at": now(), "expires_at": now() + WEEK}
        with self.tx() as db:
            db.execute(invites.insert().values(code=code, **values))
            self.log(db, admin["email"], "invite_created", code, ip)
            return invite_json(db.execute(sa.select(invites).where(invites.c.code == code)).one())

    def revoke_invite(self, code: str, admin: dict, ip: str | None) -> None:
        with self.tx() as db:
            if db.execute(self.open_invites().where(invites.c.code == code)).first() is None:
                raise AdminError(404, "not_found", "There is no such invite.")
            db.execute(invites.delete().where(invites.c.code == code))
            self.log(db, admin["email"], "invite_revoked", code, ip)

    # -- audit log -------------------------------------------------------------------

    def log(
        self, db: Connection, email: str | None, action: str, target: str | None, ip: str | None
    ) -> None:
        values = {"user_email": email, "action": action, "target": target, "ip": ip}
        db.execute(audit_log.insert().values(at=now(), **values))

    def log_action(self, admin: dict, action: str, target: str, ip: str | None) -> None:
        with self.tx() as db:
            self.log(db, admin["email"], action, target, ip)

    def audit(self, limit: int, before: int | None) -> dict:
        """A page of the log, newest first, from the entry before `before`."""
        newest = sa.select(audit_log).order_by(audit_log.c.id.desc()).limit(limit + 1)
        if before is not None:
            newest = newest.where(audit_log.c.id < before)
        with self.tx() as db:
            rows = db.execute(newest).all()
        more = len(rows) > limit
        rows = rows[:limit]
        names = ("user_email", "action", "target", "ip")
        items = [{"at": iso(r.at), **{n: getattr(r, n) for n in names}} for r in rows]
        return {"items": items, "next_cursor": str(rows[-1].id) if more else None}


def no_database() -> AdminError:
    return AdminError(503, "not_ready", "The accounts database does not answer. Try again soon.")


def bad_invite() -> AdminError:
    return AdminError(403, "invalid_invite", "This invite does not work. Ask for a new one.")


def email_taken() -> AdminError:
    return AdminError(409, "email_taken", "There is already an account with this email.")


def disabled() -> AdminError:
    return AdminError(403, "account_disabled", "This account is disabled.")
