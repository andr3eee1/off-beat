"""What clip jobs (pipeline.py) and brand matches (brand.py) share: times, cancel, retry,
delete, and telling the admin dashboard when something changes."""

from __future__ import annotations

import asyncio
import logging
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import joblog

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3  # a job that keeps taking the server down is given up
CANCELLED = "Cancelled by an admin."
ENDED = ("done", "failed")


class Cancelled(Exception):
    def __init__(self) -> None:
        super().__init__(CANCELLED)


class WrongState(Exception):
    """The job cannot do that now. The message is for the admin."""


@dataclass(kw_only=True)
class Tracked:
    """The state of a job, whatever it does."""

    status: str = "queued"
    progress: int = 0
    error: str | None = None
    attempt: int = 1
    first_attempt: int = 1  # the one that started at the upload or at the last retry
    interrupted: bool = False  # loaded unfinished, waiting for someone to ask for it
    cancelled: bool = False  # asked to stop when the current stage ends
    stage_started: float = 0.0  # monotonic
    created_at: float = field(default_factory=time.time)
    queued_at: float = field(default_factory=time.time)
    started_at: float | None = None  # of this attempt
    finished_at: float | None = None
    stage_sec: dict[str, float] = field(default_factory=dict)  # stages that ended
    owner: dict | None = None  # {id, email} of the account it was sent from

    @property
    def running(self) -> bool:
        return self.status not in ("queued", *ENDED)


SAVED = ("status", "progress", "error", "attempt", "first_attempt", "cancelled")
SAVED += ("created_at", "started_at", "finished_at", "stage_sec", "owner")


def saved(job: Tracked) -> dict:
    """The part of job.json / match.json that every job has."""
    return {name: getattr(job, name) for name in SAVED}


def read_saved(state: dict, path: Path) -> dict:
    """The fields of `Tracked` from a saved state. Older files have fewer of them."""
    fields = {name: state[name] for name in SAVED if name in state}
    fields.setdefault("created_at", path.stat().st_mtime)
    fields["queued_at"] = fields["created_at"]
    if state["status"] not in ENDED:
        if state.get("cancelled"):
            fields.update(status="failed", error=CANCELLED)
        else:
            fields.update(status="queued", interrupted=True, started_at=None)
    return fields


class JobStore:
    """Runs jobs on its own threads. Subclasses do the work in `run`."""

    lock: threading.Lock
    pool: ThreadPoolExecutor
    state_file: str

    def records(self) -> dict[str, Tracked]:
        raise NotImplementedError

    def save_state(self, job) -> None:
        raise NotImplementedError

    def run(self, job) -> None:
        raise NotImplementedError

    def first_stage(self, job) -> str:
        raise NotImplementedError

    def forget_results(self, job) -> None:
        """Drop what an attempt made, called with the lock held."""

    # -- running ---------------------------------------------------------------------

    def submit(self, job) -> None:
        with joblog.about(job):
            log.info("%s: waiting in the queue, attempt %d", job.id, job.attempt)
        self.pool.submit(self.start, job, job.attempt)
        feed.publish(self, job)

    def start(self, job, attempt: int) -> None:
        with self.lock:
            # cancelled, deleted or retried since it was queued
            if job.status != "queued" or job.attempt != attempt:
                return
            job.status = self.first_stage(job)
            job.stage_started = time.monotonic()
            job.started_at = time.time()
        feed.publish(self, job)
        with joblog.about(job):
            log.info("%s: started with %s", job.id, job.status)
            self.run(job)
            took = job.finished_at - job.started_at if job.finished_at and job.started_at else 0
            log.info("%s: %s after %.1f s", job.id, job.status, took)

    def enter(self, job, stage: str, progress: int) -> None:
        """Move a running job to its next stage, or stop it if it was cancelled."""
        with self.lock:
            self.stop_if_cancelled(job)
            if job.status != stage:
                self.close_stage(job)
                job.status = stage
                job.stage_started = time.monotonic()
                log.info("%s: %s started", job.id, stage)
            job.progress = max(job.progress, progress)
        self.save_state(job)
        feed.publish(self, job)

    def stop_if_cancelled(self, job) -> None:
        if job.cancelled:
            raise Cancelled

    def close_stage(self, job) -> None:
        job.stage_sec[job.status] = seconds = time.monotonic() - job.stage_started
        log.info("%s: %s took %.1f s", job.id, job.status, seconds)

    def end(self, job, status: str, error: str | None = None) -> None:
        """Set the last state of a job. Called with the lock held."""
        if job.running:
            self.close_stage(job)
        job.status, job.error = status, joblog.hide(error) if error else None
        job.finished_at = time.time()
        if status == "done":
            job.progress = 100

    def resume(self, job) -> None:
        """Continue a job that a restart interrupted."""
        with self.lock:
            give_up = job.attempt - job.first_attempt + 1 >= MAX_ATTEMPTS
            if give_up:
                self.end(job, "failed", self.gave_up)
            else:
                job.attempt += 1
                job.queued_at = time.time()
        self.save_state(job)
        if give_up:
            with joblog.about(job):
                log.warning("%s failed: %s", job.id, job.error)
            feed.publish(self, job)
            return
        with joblog.about(job):
            log.warning("%s: continuing after a restart, attempt %d", job.id, job.attempt)
        self.submit(job)

    gave_up = "The server kept stopping during this job, send it again."

    # -- admin actions ---------------------------------------------------------------

    def cancel(self, job_id: str):
        """A queued job stops now, a running one when its stage ends. KeyError if unknown."""
        with self.lock:
            job = self.records()[job_id]
            if job.status in ENDED:
                raise WrongState("This job has already ended.")
            if job.running:
                job.cancelled = True
            else:
                job.interrupted = False
                self.end(job, "failed", CANCELLED)
        with joblog.about(job):
            now = "when this stage ends" if job.running else "before it started"
            log.warning("%s: cancelled by an admin, stops %s", job.id, now)
        self.save_state(job)
        feed.publish(self, job)
        return job

    def retry(self, job_id: str):
        with self.lock:
            job = self.records()[job_id]
            if job.status != "failed":
                raise WrongState("Only a failed job can be tried again.")
            job.attempt += 1
            job.first_attempt = job.attempt
            job.status, job.progress, job.error, job.cancelled = "queued", 0, None, False
            job.started_at = job.finished_at = None
            job.queued_at = time.time()
            self.forget_results(job)
        with joblog.about(job):
            log.warning("%s: an admin asked to try again", job.id)
        self.save_state(job)
        self.submit(job)
        return job

    def delete(self, job_id: str) -> None:
        with self.lock:
            job = self.records()[job_id]
            if job.running:
                raise WrongState("This job is running: cancel it first.")
            del self.records()[job_id]
            job.status = "failed"  # so it does not start if it was queued
            self.forget_results(job)
        # first the state: without it the rest is not a job any more, whatever happens next
        (job.dir / self.state_file).unlink(missing_ok=True)
        shutil.rmtree(job.dir, ignore_errors=True)
        if job.dir.exists():
            log.warning("%s: some files are still in use and were left in %s", job_id, job.dir)


# -- live changes ------------------------------------------------------------------------


class Watcher:
    """One open stream. Holds the jobs that changed since it last looked."""

    def __init__(self, owner: Feed) -> None:
        self.owner = owner
        self.loop = asyncio.get_running_loop()
        self.changed = asyncio.Event()
        self.pending: dict[str, tuple] = {}

    def __enter__(self) -> Watcher:
        with self.owner.lock:
            self.owner.watchers.add(self)
        return self

    def __exit__(self, *_) -> None:
        with self.owner.lock:
            self.owner.watchers.discard(self)

    def put(self, store: JobStore | None, job: Tracked | None) -> None:
        if job is not None:
            self.pending[job.id] = (store, job)
        self.changed.set()

    def wake(self, store: JobStore | None = None, job: Tracked | None = None) -> None:
        try:
            self.loop.call_soon_threadsafe(self.put, store, job)
        except RuntimeError:  # its event loop is closed
            pass

    async def next(self, timeout: float) -> list[tuple]:
        """The (store, job) pairs that changed. Raises TimeoutError after `timeout`."""
        await asyncio.wait_for(self.changed.wait(), timeout)
        self.changed.clear()
        pending, self.pending = self.pending, {}
        return list(pending.values())


class Feed:
    """Sends every change of a job to the open streams."""

    def __init__(self) -> None:
        self.lock = threading.RLock()  # `close` may run in a signal handler
        self.watchers: set[Watcher] = set()
        self.closed = False

    def watch(self) -> Watcher:
        return Watcher(self)

    def publish(self, store: JobStore, job: Tracked) -> None:
        with self.lock:
            for watcher in self.watchers:
                watcher.wake(store, job)

    def close(self) -> None:
        """End every stream: the server waits for them before it stops."""
        self.closed = True
        with self.lock:
            for watcher in list(self.watchers):
                watcher.wake()


feed = Feed()
