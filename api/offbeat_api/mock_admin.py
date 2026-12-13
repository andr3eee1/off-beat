"""Mock of the admin area: the real accounts code on a database in memory, and made-up jobs.

It starts from contracts/mocks/admin_*.mock.json, with the times moved so they end now.
Three made-up jobs go through the queue one after the other, again and again, so the
dashboard always has something to show. Only for OFFBEAT_PIPELINE=mock: the password below
is public.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncIterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher

from . import accounts, mock
from .accounts import Accounts, AdminError, iso
from .admin_routes import Backend
from .jobstore import CANCELLED, ENDED, feed

PASSWORD = "mock-password"
MOCKS_WRITTEN = datetime(2026, 12, 13, 12, tzinfo=UTC)  # "now" in the mock files

QUEUED_SEC = mock.TIMELINE[0][1]
RUN_SEC = mock.TIMELINE[-1][1] - QUEUED_SEC
STAGES = ("analysis", "render", "copy")
STREAM_EVERY = 0.5  # seconds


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


def mock_accounts(shift: timedelta) -> Accounts:
    """Accounts in memory with the users, invites and audit log of the mock files."""
    db_accounts = Accounts("sqlite://", PasswordHasher(time_cost=1, memory_cost=1024))
    hashed = db_accounts.hash(PASSWORD)

    def rows(items: list[dict]) -> list[dict]:
        times = ("at", "created_at", "last_login_at", "expires_at")
        return [{k: parse(v) if v and k in times else v for k, v in i.items()} for i in items]

    with db_accounts.tx() as db:
        people = [{**u, "password_hash": hashed} for u in rows(load("users", shift)["users"])]
        db.execute(accounts.users.insert(), people)
        db.execute(accounts.invites.insert(), rows(load("invites", shift)["invites"]))
        db.execute(accounts.audit_log.insert(), rows(load("audit", shift)["items"])[::-1])
    return db_accounts


class MockJobs:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.started = accounts.now()
        shift = self.started - MOCKS_WRITTEN
        self.base_stats: dict = load("stats", shift)
        self.logs: dict = load("job_detail", shift)["log_tail"]
        self.jobs: list[dict] = load("jobs", shift)["items"]

        queue = load("queue", shift)
        self.max_jobs: int = queue["max_jobs"]
        demo = queue["running"] + queue["queued"]
        self.demo = {j["id"] for j in demo}
        self.jobs += demo
        self.start_over(demo, self.started)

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
        t = accounts.now()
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

    def all(self) -> list[dict]:
        """Every job: the running ones, the queue, then the rest."""
        with self.lock:
            queue = self.queue()
            ended = [public(j) for j in self.jobs if j["status"] in ENDED]
            return queue["running"] + queue["queued"] + ended

    def detail(self, job_id: str) -> dict:
        with self.lock:
            job = public(self.job(job_id))
        clips = mock.done_status(job_id)["clips"][: job["clip_count"]]
        has_logs = job["started_at"] and job["kind"] == "clips"
        logs = self.logs if has_logs else {"audio": [], "render": []}
        return {**job, "clips": clips, "log_tail": logs}

    def cancel(self, job_id: str) -> dict:
        with self.lock:
            job = self.job(job_id)
            if job["status"] in ENDED:
                raise AdminError(409, "wrong_state", "This job has already ended.")
            job.update(status="failed", error=CANCELLED, finished_at=iso(accounts.now()))
            return public(job)

    def retry(self, job_id: str) -> dict:
        with self.lock:
            job = self.job(job_id)
            if job["status"] != "failed":
                raise AdminError(409, "wrong_state", "Only a failed job can be tried again.")
            job["attempt"] += 1
            self.enqueue(job, accounts.now())
            return public(job)

    def delete(self, job_id: str) -> None:
        with self.lock:
            job = self.job(job_id)
            if job in self.running():
                raise AdminError(409, "wrong_state", "This job is running: cancel it first.")
            self.jobs.remove(job)

    def stats(self) -> dict:
        uptime = int((accounts.now() - self.started).total_seconds())
        queued = len(self.queue()["queued"])
        return {**self.base_stats, "queue_length": queued, "uptime_sec": uptime}

    async def watch(self, ping_every: float) -> AsyncIterator[dict | None]:
        """The jobs in the queue, then every change. None when it is time for a ping."""
        loop = asyncio.get_running_loop()
        seen: dict[str, tuple] = {}
        first = True
        ping_at = loop.time() + ping_every
        while not feed.closed:
            for job in self.all():
                key = (job["status"], job["progress"], job["attempt"])
                if seen.get(job["id"]) != key and not (first and job["status"] in ENDED):
                    yield job
                seen[job["id"]] = key
            first = False
            if loop.time() >= ping_at:
                ping_at = loop.time() + ping_every
                yield None
            await asyncio.sleep(STREAM_EVERY)


def public(job: dict) -> dict:
    return deepcopy({k: v for k, v in job.items() if k != "queued_at"})


_backend: Backend | None = None
_backend_lock = threading.Lock()


def backend() -> Backend:
    global _backend
    with _backend_lock:
        if _backend is None:
            _backend = Backend(mock_accounts(accounts.now() - MOCKS_WRITTEN), MockJobs())
        return _backend
