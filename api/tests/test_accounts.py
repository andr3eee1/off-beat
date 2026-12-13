"""Accounts on a real database: SQLite, and PostgreSQL when OFFBEAT_TEST_DATABASE_URL is set.

The rules of the endpoints are tested in test_mock_admin.py, which runs the same code.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
import sqlalchemy as sa
from argon2 import PasswordHasher
from offbeat_api import accounts, admin
from offbeat_api.accounts import Accounts, AdminError

POSTGRES = os.environ.get("OFFBEAT_TEST_DATABASE_URL")
PASSWORD = "a long password"
CODE = "first-admin-code"


@pytest.fixture(params=["sqlite", "postgres"])
def url(request, tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_INVITE_CODE", CODE)
    if request.param == "sqlite":
        return f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    if not POSTGRES:
        pytest.skip("set OFFBEAT_TEST_DATABASE_URL to test on PostgreSQL (its tables are dropped)")
    engine = sa.create_engine(POSTGRES)
    accounts.meta.drop_all(engine)
    engine.dispose()
    return POSTGRES


def open_accounts(url):
    return Accounts(url, PasswordHasher(time_cost=1, memory_cost=1024))


@pytest.fixture
def db(url):
    return open_accounts(url)


@pytest.fixture
def boss(db):
    user, _ = db.register("Boss@x.test", PASSWORD, "Boss", CODE, "1.1.1.1")
    return user


@pytest.fixture
def later(monkeypatch):
    start, moved = accounts.now(), [timedelta()]
    monkeypatch.setattr(accounts, "now", lambda: start + moved[0])

    def move(**time):
        moved[0] += timedelta(**time)

    return move


def refused(code, call, *args):
    with pytest.raises(AdminError) as e:
        call(*args)
    assert e.value.code == code
    return e.value


def test_first_admin_code_works_once(db, boss):
    assert boss["email"] == "boss@x.test"
    refused("invalid_invite", db.register, "b@x.test", PASSWORD, "B", CODE, None)


def test_wrong_code_makes_no_account(db):
    refused("invalid_invite", db.register, "b@x.test", PASSWORD, "B", "wrong", None)
    assert db.list_users() == []


@pytest.mark.parametrize("code", [None, "", " "])
@pytest.mark.parametrize("first_code", [CODE, ""])
def test_no_code_makes_a_user(db, monkeypatch, code, first_code):
    monkeypatch.setenv("ADMIN_INVITE_CODE", first_code)  # "" must not match an empty code
    assert db.register("b@x.test", PASSWORD, "B", code, None)[0]["role"] == "user"


def test_first_admin_code_works_after_users_registered(db):
    db.register("u@x.test", PASSWORD, "U", None, None)
    assert db.register("b@x.test", PASSWORD, "B", CODE, None)[0]["role"] == "admin"


def test_two_admins_demoting_each_other_leave_one(db, boss):
    code = db.create_invite(None, boss, None)["code"]
    other, _ = db.register("o@x.test", PASSWORD, "O", code, None)
    db.change_user(other["id"], boss, None, role="user")
    # the other one was still an admin when their request came in
    refused("last_admin", db.change_user, boss["id"], other, None, None, "user")
    refused("last_admin", db.change_user, boss["id"], other, None, True)
    assert [u["role"] for u in db.list_users()] == ["admin", "user"]


def test_invite_used_by_many_at_once_gives_one_account(db, boss):
    code = db.create_invite(None, boss, None)["code"]

    def register(n):
        try:
            return db.register(f"u{n}@x.test", PASSWORD, "U", code, f"1.1.1.{n}")
        except AdminError as e:
            return e.code

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(register, range(8)))
    assert results.count("invalid_invite") == 7
    assert len(db.list_users()) == 2
    assert db.list_invites() == []


def test_invite_expires(db, boss, later):
    code = db.create_invite("New@x.test", boss, None)["code"]
    later(days=7, seconds=1)
    refused("invalid_invite", db.register, "new@x.test", PASSWORD, "N", code, None)


def test_everything_is_still_there_after_a_restart(url, db, boss):
    _, token = db.login("boss@x.test", PASSWORD, None)
    again = open_accounts(url)
    assert again.session_user(token)[0]["email"] == "boss@x.test"
    assert again.list_users() == db.list_users()
    with again.tx() as tx:
        assert tx.scalar(sa.select(sa.func.count()).select_from(accounts.schema_version)) == len(
            accounts.MIGRATIONS
        )


def test_new_migrations_run_once(url, db, monkeypatch):
    ran = []
    monkeypatch.setattr(accounts, "MIGRATIONS", [*accounts.MIGRATIONS, ran.append])
    open_accounts(url)
    open_accounts(url)
    assert len(ran) == 1


def test_secrets_are_not_stored(db, boss):
    _, token = db.login("boss@x.test", PASSWORD, None)
    refused("wrong_login", db.login, "boss@x.test", "not the password", None)
    with db.tx() as tx:
        tables = [accounts.users, accounts.sessions, accounts.audit_log]
        dump = str([tx.execute(sa.select(t)).all() for t in tables])
    assert "$argon2id$" in dump
    assert not any(s in dump for s in (PASSWORD, token, "not the password"))


def test_used_session_is_renewed(db, boss, later):
    _, token = db.login("boss@x.test", PASSWORD, None)
    assert db.session_user(token)[1] is False
    later(days=6)
    assert db.session_user(token)[1] is True
    later(days=6)
    assert db.session_user(token)[0]["id"] == boss["id"]
    later(days=7)
    refused("no_session", db.session_user, token)


def test_disabling_ends_the_sessions(db, boss):
    code = db.create_invite(None, boss, None)["code"]
    other, token = db.register("o@x.test", PASSWORD, "O", code, None)
    db.change_user(other["id"], boss, None, off=True)
    refused("account_disabled", db.session_user, token)
    db.change_user(other["id"], boss, None, off=False)
    refused("no_session", db.session_user, token)


def test_parallel_guesses_are_counted(db, boss):
    def guess(_):
        with pytest.raises(AdminError) as e:
            db.login("boss@x.test", "bad", "9.9.9.9")
        return e.value.code

    with ThreadPoolExecutor(10) as pool:
        codes = list(pool.map(guess, range(20)))
    assert codes.count("wrong_login") == 5 and codes.count("too_many_tries") == 15
    db.login("boss@x.test", PASSWORD, "2.2.2.2")  # someone else's guesses do not lock you out


def test_audit_pages(db, boss):
    for n in range(5):
        db.log_action(boss, "job_retried", f"job_{n}", "1.1.1.1")
    first = db.audit(3, None)
    assert [i["target"] for i in first["items"]] == ["job_4", "job_3", "job_2"]
    second = db.audit(3, int(first["next_cursor"]))
    assert [i["action"] for i in second["items"]] == ["job_retried", "job_retried", "register"]
    assert second["next_cursor"] is None


# -- command line --------------------------------------------------------------------------


@pytest.fixture
def cli(url, monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(admin, "load_env", lambda: None)

    def run(command, email, *passwords, more=()):
        answers = iter(passwords)
        monkeypatch.setattr(admin.getpass, "getpass", lambda _: next(answers))
        code = admin.main([command, "--email", email, *more])
        return code, "".join(capsys.readouterr())

    return run


def test_cli_creates_an_admin_and_resets_the_password(cli, url):
    assert cli("create-admin", "Me@x.test", PASSWORD, PASSWORD)[0] == 0
    db = open_accounts(url)
    user, token = db.login("me@x.test", PASSWORD, None)
    assert user["name"] == "Me"

    new = "another password"
    code, out = cli("reset-password", "me@x.test", new, new)
    assert code == 0 and new not in out
    refused("no_session", db.session_user, token)
    refused("wrong_login", db.login, "me@x.test", PASSWORD, None)
    db.login("me@x.test", new, None)


def test_cli_changes_a_role(cli, url):
    db = open_accounts(url)
    db.register("me@x.test", PASSWORD, "Me", None, None)
    code, out = cli("set-role", "Me@x.test", more=["--role", "admin"])
    assert code == 0 and "admin" in out
    assert db.list_users()[0]["role"] == "admin"
    assert db.audit(1, None)["items"][0]["action"] == "user_promoted"
    code, out = cli("set-role", "me@x.test", more=["--role", "user"])
    assert code == 1 and "last admin" in out
    assert cli("set-role", "no@x.test", more=["--role", "admin"])[0] == 1


@pytest.mark.parametrize(
    ("command", "email", "passwords", "words"),
    [
        ("create-admin", "me@x.test", ["short"], "10 to 200"),
        ("create-admin", "me@x.test", [PASSWORD, PASSWORD + "!"], "not the same"),
        ("create-admin", "me", [PASSWORD, PASSWORD], "not an email"),
        ("reset-password", "no@x.test", [PASSWORD, PASSWORD], "no such user"),
    ],
)
def test_cli_says_what_is_wrong(cli, command, email, passwords, words):
    code, out = cli(command, email, *passwords)
    assert code == 1 and words in out
