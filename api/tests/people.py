"""Logs test clients in: making a job needs an account."""

from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from offbeat_api import accounts, main, mock_admin

QUICK = PasswordHasher(time_cost=1, memory_cost=1024)
PASSWORD = "a long password"


def log_in(client, email, password=PASSWORD):
    res = client.post("/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return client


def mock_client(email="admin@offbeat.test"):
    return log_in(TestClient(main.app), email, mock_admin.PASSWORD)


def admin_client(monkeypatch, matches=None):
    """An admin of the real server, with accounts in memory. They have no limit on jobs."""
    people = accounts.Accounts("sqlite://", QUICK)
    people.create_admin("admin@x.test", "Admin", PASSWORD)
    monkeypatch.setattr(main, "_accounts", people)
    if matches:
        monkeypatch.setattr(main, "_matches", matches)
    return log_in(TestClient(main.app), "admin@x.test")
