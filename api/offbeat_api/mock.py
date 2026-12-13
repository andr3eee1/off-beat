"""Mock pipeline: fake jobs that walk through every stage on a timer.

Every job ends on the finished job from contracts/mocks/job_status.mock.json,
padded to 10 clips with a 2-week calendar, so the web app can run its whole
flow before the real pipeline is wired in.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
JOB_MOCK = REPO_ROOT / "contracts" / "mocks" / "job_status.mock.json"

# (stage, ends at seconds after creation, progress at start, progress at end)
TIMELINE: list[tuple[str, float, int, int]] = [
    ("queued", 1.5, 0, 5),
    ("analyzing", 5.0, 5, 30),
    ("rendering", 11.0, 30, 85),
    ("generating_copy", 14.0, 85, 99),
]

TEMPLATES = ["pov_lyrics", "photo_dump", "drop_transition", "karaoke", "behind_the_scenes"]

CAPTIONS = [
    "Turn it up for the second verse.",
    "Shot every frame of this on one phone.",
    "Sing the chorus back to me.",
    "The night we finished this one.",
    "This beat lives in my head rent free.",
]

TEMPLATE_HASHTAG = {
    "pov_lyrics": "#pov",
    "photo_dump": "#photodump",
    "drop_transition": "#beatdrop",
    "karaoke": "#singalong",
    "behind_the_scenes": "#bts",
}

POST_TIMES = ["12:00", "18:30", "19:00", "21:00"]


def clips_dir() -> Path:
    default = Path(__file__).resolve().parents[1] / "mock-clips"
    return Path(os.environ.get("MOCK_CLIPS_DIR") or default)


def sample_files() -> list[Path]:
    folder = clips_dir()
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.suffix.lower() == ".mp4")


def now() -> float:
    """Clock used for job progress; tests replace it."""
    return time.monotonic()


@dataclass
class MockJob:
    id: str
    created_at: float
    artist_name: str | None = None
    track_title: str | None = None
    files: list[str] = field(default_factory=list)


class MockStore:
    def __init__(self) -> None:
        self.jobs: dict[str, MockJob] = {}

    def create(self, **kwargs) -> MockJob:
        job = MockJob(id=f"job_{secrets.token_hex(6)}", created_at=now(), **kwargs)
        self.jobs[job.id] = job
        return job

    def get(self, job_id: str) -> MockJob | None:
        if job_id in self.jobs:
            return self.jobs[job_id]
        if job_id == "job_mock_001":
            # The id used in the contract mock is always there and always done.
            return MockJob(id=job_id, created_at=float("-inf"))
        return None


def job_status(job: MockJob) -> dict:
    elapsed = max(0.0, now() - job.created_at)
    start = 0.0
    for stage, until, lo, hi in TIMELINE:
        if elapsed < until:
            ratio = (elapsed - start) / (until - start)
            return {
                "id": job.id,
                "status": stage,
                "progress": round(lo + ratio * (hi - lo)),
                "error": None,
                "clips": [],
                "calendar": [],
                "export_zip_url": None,
            }
        start = until
    return done_status(job.id)


def done_status(job_id: str) -> dict:
    base = json.loads(JOB_MOCK.read_text(encoding="utf-8"))
    clips = ten_clips(base["clips"])
    return {
        **base,
        "id": job_id,
        "clips": clips,
        "calendar": two_week_plan(base.get("calendar") or [], clips),
        "export_zip_url": f"/jobs/{job_id}/export",
    }


def ten_clips(base: list[dict]) -> list[dict]:
    """Pad the contract mock's clips to 10, cycling through the templates."""
    clips = deepcopy(base)
    for i in range(len(clips), 10):
        n = f"{i + 1:02d}"
        template = TEMPLATES[i % len(TEMPLATES)]
        clips.append(
            {
                "id": f"clip_{n}",
                "template": template,
                "url": f"/clips/clip_{n}",
                "duration_sec": round(7 + (i * 3.7) % 13, 1),
                "caption": CAPTIONS[i % len(CAPTIONS)],
                "hashtags": ["#newmusic", "#fyp", TEMPLATE_HASHTAG[template]],
            }
        )
    return clips


def two_week_plan(base: list[dict], clips: list[dict]) -> list[dict]:
    """Keep the mock's entries and give every other clip a slot over 14 days."""
    plan = deepcopy(base)
    planned = {e["clip_id"] for e in base}
    used_days = {e["day"] for e in base}
    free_days = [d for d in range(1, 15) if d not in used_days]
    n = 0
    for clip in clips:
        if clip["id"] in planned:
            continue
        day = free_days[min(len(free_days) - 1, round(n * len(free_days) / 8))]
        plan.append(
            {
                "day": day,
                "clip_id": clip["id"],
                "platform": "instagram_reels" if n % 2 == 0 else "tiktok",
                "best_time": POST_TIMES[n % len(POST_TIMES)],
            }
        )
        n += 1
    return sorted(plan, key=lambda e: e["day"])
