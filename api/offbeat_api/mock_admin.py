"""Mock of the accounts and the dashboard: the real accounts code on a database in memory,
and made-up jobs.

It starts from the files in contracts/mocks/, with the times moved so they end now.
Three made-up jobs go through the queue one after the other, again and again, so the
dashboard always has something to show. Only for OFFBEAT_PIPELINE=mock: the password below
is public.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import threading
from collections import Counter
from collections.abc import AsyncIterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path

from argon2 import PasswordHasher

from . import accounts, joboutput, mock, mock_brand
from .accounts import Accounts, AdminError, iso
from .admin_jobs import clip_job
from .auth_routes import Backend
from .jobstore import CANCELLED, ENDED, feed

PASSWORD = "mock-password"
MOCKS_WRITTEN = datetime(2026, 12, 13, 12, tzinfo=UTC)  # "now" in the mock files

QUEUED_SEC = mock.TIMELINE[0][1]
RUN_SEC = mock.TIMELINE[-1][1] - QUEUED_SEC
STAGES = ("analysis", "render", "copy")
STREAM_EVERY = 0.5  # seconds


def parse(t: str) -> datetime:
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def load(name: str, shift: timedelta, area: str = "admin") -> dict:
    """A contract mock, with its times moved by `shift`."""

    def move(value):
        if isinstance(value, dict):
            return {
                k: iso(parse(v) + shift) if v and (k == "at" or k.endswith("_at")) else move(v)
                for k, v in value.items()
            }
        return [move(v) for v in value] if isinstance(value, list) else value

    path = mock.REPO_ROOT / "contracts" / "mocks" / f"{area}_{name}.mock.json"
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
        for person in people:
            del person["job_count"]
        db.execute(accounts.users.insert(), people)
        db.execute(accounts.invites.insert(), rows(load("invites", shift)["invites"]))
        db.execute(accounts.audit_log.insert(), rows(load("audit", shift)["items"])[::-1])
    return db_accounts


class MockJobs:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.made = tempfile.TemporaryDirectory(prefix="offbeat-mock-", ignore_cleanup_errors=True)
        self.folder = Path(self.made.name)
        self.started = accounts.now()
        shift = self.started - MOCKS_WRITTEN
        self.base_stats: dict = load("stats", shift)
        self.logs: dict = load("job_detail", shift)["log_tail"]
        self.jobs: list[dict] = load("jobs", shift)["items"]

        self.matches: list[dict] = load("matches", shift, "account")["items"]
        # (who, what, when) of everything sent from the pages while logged in
        self.sent: list[tuple[str, mock.MockJob | mock_brand.MockMatch, str]] = []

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

    # -- of one account --------------------------------------------------------------

    def send(self, user: dict, job: mock.MockJob | mock_brand.MockMatch) -> None:
        with self.lock:
            self.sent.append((user["id"], job, iso(accounts.now())))

    def active(self, user_id: str) -> int:
        """Only what was sent from the pages: the made-up ones never stop running."""
        with self.lock:
            mine = [job for owner, job, _ in self.sent if owner == user_id]
        states = [
            mock.job_status(j) if isinstance(j, mock.MockJob) else mock_brand.match_status(j)
            for j in mine
        ]
        return sum(state["status"] not in ENDED for state in states)

    def owner(self, job_id: str) -> dict | None:
        """The {id} of the account that has a job or a match."""
        with self.lock:
            for user_id, job, _ in self.sent:
                if job.id == job_id:
                    return {"id": user_id}
            return next((j["owner"] for j in self.jobs if j["id"] == job_id), None)

    def job_counts(self) -> dict[str, int]:
        with self.lock:
            owners = [j["owner"]["id"] for j in self.jobs if j["owner"]]
            return Counter(owners + [user_id for user_id, _, _ in self.sent])

    def clip_jobs_of(self, user_id: str) -> list[dict]:
        mine = [j for j in self.all() if j["owner"] and j["owner"]["id"] == user_id]
        found = [clip_job(j) for j in mine if j["kind"] == "clips"]
        with self.lock:
            sent = list(self.sent)
        for owner, job, at in sent:
            if owner == user_id and isinstance(job, mock.MockJob):
                names = {"artist_name": job.artist_name, "track_title": job.track_title}
                state = mock.job_status(job)
                clips = len(state["clips"])
                found.append(clip_job({**state, **names, "created_at": at, "clip_count": clips}))
        return found

    def matches_of(self, user_id: str) -> list[dict]:
        mine = {j["id"] for j in self.all() if j["owner"] and j["owner"]["id"] == user_id}
        found = [m for m in self.matches if m["id"] in mine]
        with self.lock:
            sent = list(self.sent)
        for owner, match, at in sent:
            if owner == user_id and isinstance(match, mock_brand.MockMatch):
                state = mock_brand.match_status(match)
                found.append(
                    {
                        "id": match.id,
                        "brief": match.brief,
                        "length": match.length,
                        "status": state["status"],
                        "progress": state["progress"],
                        "created_at": at,
                        "track_count": len(state["results"]),
                        "url": f"/brand/matches/{match.id}",
                    }
                )
        return found

    def public_status(self, job_id: str) -> dict | None:
        """The answer of GET /jobs/{id} for a made-up job, so the links to it work."""
        with self.lock:
            job = next((j for j in self.all() if j["id"] == job_id and j["kind"] == "clips"), None)
        if job is None:
            return None
        done = mock.done_status(job_id)
        if job["status"] != "done":
            done.update(clips=[], calendar=[], export_zip_url=None)
        return {**done, **{k: job[k] for k in ("status", "progress", "error")}}

    # -- one job ---------------------------------------------------------------------

    def detail(self, job_id: str) -> dict:
        with self.lock:
            job = public(self.job(job_id))
        clips = mock.done_status(job_id)["clips"][: job["clip_count"]]
        has_logs = job["started_at"] and job["kind"] == "clips"
        logs = self.logs if has_logs else {"audio": [], "render": []}
        return {**job, "clips": clips, "log_tail": logs}

    def outputs(self, job_id: str) -> list[joboutput.Output]:
        """Made-up files, written in a temporary folder each time someone asks."""
        job = self.detail(job_id)
        folder = self.folder / job_id
        (folder / "input").mkdir(parents=True, exist_ok=True)
        times = {k: v for k, v in job["stage_sec"].items() if v is not None}
        lines = [f"{job['created_at']} INFO jobstore: {job_id}: waiting in the queue, attempt 1"]
        lines += [f"{job['started_at']} INFO jobstore: {k} took {v} s" for k, v in times.items()]
        if job["error"]:
            lines.append(f"{job['finished_at']} WARNING pipeline: {job_id} failed: {job['error']}")
        record = "job.json" if job["kind"] == "clips" else "match.json"
        hidden = ("clips", "log_tail")
        state = {k: v for k, v in job.items() if k not in hidden}
        files = {"api.log": "\n".join(lines), record: json.dumps(state, indent=1)}
        for stage, log in job["log_tail"].items():
            if log:
                files[f"{stage}.log"] = "\n".join(log)
                files[f"{stage}.out"] = json.dumps({"mock": True})
        for name, text in files.items():
            (folder / name).write_text(text + "\n", encoding="utf-8")
        if job["kind"] == "clips":
            shutil.copyfile(mock_brand.tone(6), folder / "input" / "track.wav")
            if samples := mock.sample_files():
                (folder / "framed" / "views").mkdir(parents=True, exist_ok=True)
                shutil.copyfile(samples[0], folder / "framed" / "views" / "media_01.singer.mp4")
        return joboutput.find(folder)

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
