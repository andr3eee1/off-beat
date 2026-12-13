"""The clip jobs and brand matches of this server, as the admin dashboard sees them."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import threading
import time
from collections import Counter
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

from . import joblog, joboutput
from .accounts import AdminError, iso
from .brand import Match, Matches
from .jobstore import ENDED, JobStore, Tracked, WrongState, feed
from .pipeline import REPO_ROOT, Job, Pipeline

STAGES = {"analysis": "analyzing", "render": "rendering", "copy": "generating_copy"}
LOG_LINES = 200
DAY = 24 * 3600
STORAGE_EVERY = 60  # seconds; adding up every file takes a while


def when(t: float | None) -> str | None:
    return iso(datetime.fromtimestamp(t, UTC)) if t is not None else None


def describe(store: JobStore, job: Tracked) -> dict:
    """A job as in contracts/admin.schema.json."""
    if isinstance(store, Matches):
        store.tick(job)
    with store.lock:
        clips = isinstance(job, Job)
        seconds = dict(job.stage_sec)
        if job.running:
            seconds[job.status] = time.monotonic() - job.stage_started
        until = job.finished_at or time.time()
        return {
            "id": job.id,
            "kind": "clips" if clips else "brand_match",
            "artist_name": job.artist_name if clips else None,
            "track_title": job.track_title if clips else None,
            "status": job.status,
            "progress": job.progress,
            "error": job.error,
            "attempt": job.attempt,
            "created_at": when(job.created_at),
            "started_at": when(job.started_at),
            "finished_at": when(job.finished_at),
            "duration_sec": round(max(0, until - job.started_at), 1) if job.started_at else None,
            "stage_sec": {
                name: round(seconds[stage], 1) if stage in seconds else None
                for name, stage in STAGES.items()
            },
            "clip_count": len(job.clips) if clips else 0,
            "owner": job.owner,
        }


def clip_job(job: dict) -> dict:
    """A job as in GET /account/jobs."""
    names = ("id", "artist_name", "track_title", "status", "progress", "created_at", "clip_count")
    return {**{n: job[n] for n in names}, "url": f"/jobs/{job['id']}"}


def brand_match(match: Match, state: dict) -> dict:
    """A match as in GET /account/matches."""
    return {
        "id": match.id,
        "brief": match.brief,
        "length": match.length,
        "status": state["status"],
        "progress": state["progress"],
        "created_at": when(match.created_at),
        "track_count": len(state["results"]),
        "url": f"/brand/matches/{match.id}",
    }


def tail(path: Path) -> list[str]:
    """The last lines of a log, without reading all of it."""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, path.stat().st_size - 200_000))
            text = f.read().decode("utf-8", errors="replace")
            return joblog.hide(text).splitlines()[-LOG_LINES:]
    except OSError:
        return []


class AdminJobs:
    def __init__(self, pipeline: Pipeline, matches: Matches) -> None:
        self.pipeline = pipeline
        self.stores: list[JobStore] = [pipeline, matches]

    def jobs(self) -> list[tuple[JobStore, Tracked]]:
        found = []
        for store in self.stores:
            with store.lock:
                found += [(store, job) for job in store.records().values()]
        return found

    def active(self, user_id: str) -> int:
        """How many jobs of a user wait or run. One that a restart interrupted does neither
        until someone opens it."""
        return sum(
            job.owner is not None
            and job.owner["id"] == user_id
            and job.status not in ENDED
            and not job.interrupted
            for _, job in self.jobs()
        )

    def all(self) -> list[dict]:
        return [describe(store, job) for store, job in self.jobs()]

    def job_counts(self) -> dict[str, int]:
        return Counter(job.owner["id"] for _, job in self.jobs() if job.owner)

    def jobs_of(self, user_id: str) -> list[tuple[JobStore, Tracked]]:
        return [(s, j) for s, j in self.jobs() if j.owner and j.owner["id"] == user_id]

    def clip_jobs_of(self, user_id: str) -> list[dict]:
        return [clip_job(describe(s, j)) for s, j in self.jobs_of(user_id) if isinstance(j, Job)]

    def matches_of(self, user_id: str) -> list[dict]:
        mine = self.jobs_of(user_id)
        return [brand_match(j, s.status(j)) for s, j in mine if isinstance(j, Match)]

    def queue(self) -> dict:
        # One that waits after a restart until someone opens it is not in the queue.
        active = [(s, j) for s, j in self.jobs() if not j.interrupted]
        running = sorted((p for p in active if p[1].running), key=lambda p: p[1].started_at or 0)
        queued = sorted(
            (p for p in active if p[1].status == "queued"), key=lambda p: p[1].queued_at
        )
        return {
            "max_jobs": self.pipeline.workers,
            "running": [describe(*p) for p in running],
            "queued": [describe(*p) for p in queued],
        }

    def find(self, job_id: str) -> tuple[JobStore, Tracked]:
        for store in self.stores:
            with store.lock:
                if job := store.records().get(job_id):
                    return store, job
        raise AdminError(404, "not_found", "There is no such job.")

    def detail(self, job_id: str) -> dict:
        store, job = self.find(job_id)
        if isinstance(job, Match):
            logs = sorted(job.work.glob("tracks/*/*.log"))
            lines = [f"{p.parent.name}/{p.name}: {line}" for p in logs for line in tail(p)]
            log_tail = {"audio": [], "render": lines[-LOG_LINES:]}
        else:
            # an attempt that reuses the analysis has no audio log of its own
            analysed = job.analysis.parent if job.analysis else job.work
            log_tail = {
                "audio": tail(analysed / "audio.log"),
                "render": tail(job.work / "render.log"),
            }
        clips = store.status(job)["clips"] if isinstance(job, Job) else []
        return {**describe(store, job), "clips": clips, "log_tail": log_tail}

    def outputs(self, job_id: str) -> list[joboutput.Output]:
        return joboutput.find(self.find(job_id)[1].dir)

    def act(self, action: str, job_id: str) -> tuple[JobStore, Tracked]:
        store, job = self.find(job_id)
        try:
            getattr(store, action)(job_id)
        except KeyError:
            raise AdminError(404, "not_found", "There is no such job.") from None
        except WrongState as e:
            raise AdminError(409, "wrong_state", str(e)) from None
        return store, job

    def cancel(self, job_id: str) -> dict:
        return describe(*self.act("cancel", job_id))

    def retry(self, job_id: str) -> dict:
        return describe(*self.act("retry", job_id))

    def delete(self, job_id: str) -> None:
        self.act("delete", job_id)

    async def watch(self, ping_every: float) -> AsyncIterator[dict | None]:
        """The jobs in the queue, then every change. None when it is time for a ping."""
        loop = asyncio.get_running_loop()
        with feed.watch() as watcher:
            queue = self.queue()
            for job in queue["running"] + queue["queued"]:
                yield job
            ping_at = loop.time() + ping_every
            while not feed.closed:
                try:
                    changed = await watcher.next(max(0, ping_at - loop.time()))
                except TimeoutError:
                    ping_at = loop.time() + ping_every
                    yield None
                    continue
                for store, job in changed:
                    yield describe(store, job)

    def stats(self) -> dict:
        jobs = [job for _, job in self.jobs()]
        since = time.time() - DAY
        failed = [j for j in jobs if j.status == "failed" and (j.finished_at or 0) >= since]
        times = [
            j.finished_at - j.started_at
            for j in jobs
            if j.status == "done" and j.started_at and j.finished_at and j.finished_at >= since
        ]
        root = self.pipeline.root
        return {
            "jobs_total": len(jobs),
            "jobs_24h": sum(j.created_at >= since for j in jobs),
            "failed_24h": len(failed),
            "avg_job_sec_24h": round(sum(times) / len(times), 1) if times else None,
            "queue_length": sum(j.status == "queued" and not j.interrupted for j in jobs),
            "storage_used_bytes": storage_used(root),
            "disk_free_bytes": shutil.disk_usage(root if root.exists() else root.anchor).free,
            "gpu": gpu(),
            "uptime_sec": int(time.monotonic() - STARTED),
            "version": VERSION,
        }


# -- the server --------------------------------------------------------------------------


def ask(cmd: list[str]) -> str | None:
    """First line a command prints, or None."""
    try:
        done = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=10)
        return done.stdout.strip().splitlines()[0] if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return None


@cache
def gpu() -> dict | None:
    name = ask(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"])
    return {"name": name} if name else None


_used: dict[Path, tuple[float, int]] = {}
_used_lock = threading.Lock()


def storage_used(root: Path) -> int:
    with _used_lock:
        at, used = _used.get(root, (float("-inf"), 0))
        if time.monotonic() - at >= STORAGE_EVERY:
            used = folder_size(root)
            _used[root] = (time.monotonic(), used)
        return used


def folder_size(folder: Path) -> int:
    total = 0
    for path, _, files in os.walk(folder):
        for name in files:
            try:
                total += os.lstat(os.path.join(path, name)).st_size
            except OSError:  # deleted meanwhile
                continue
    return total


STARTED = time.monotonic()
# asked once, at the start: a later `git pull` does not change the code that runs
VERSION = ask(["git", "rev-parse", "--short", "HEAD"]) or "unknown"
