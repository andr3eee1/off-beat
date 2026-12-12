"""Real pipeline: upload -> audio analysis -> render -> copy.

Each job gets a folder under STORAGE_DIR (default `storage/` at the repo root,
gitignored) with the uploads, `analysis.json` and the rendered clips. Audio and
render are separate uv projects with their own dependencies, so each stage runs
as `uv run --directory <area> python -m <package> ...` in a subprocess. Jobs run
on a small thread pool (OFFBEAT_MAX_JOBS, default 1) so two renders never fight
over the CPU.

Settings (env):
- STORAGE_DIR: where job folders go.
- OFFBEAT_MAX_JOBS: jobs processed at the same time (default 1).
- OFFBEAT_LYRICS: "0" skips Whisper (faster, but no lyric text in clips).
- OFFBEAT_FACES: "0" skips keeping the artist's face in frame (see faces.py).
- OFFBEAT_UV: path to the uv binary (default: `uv` on PATH).
"""

from __future__ import annotations

import json
import math
import os
import secrets
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from . import copywriting, faces

REPO_ROOT = Path(__file__).resolve().parents[2]
AUDIO_DIR = REPO_ROOT / "audio"
RENDER_DIR = REPO_ROOT / "render"

# render's template names -> contract template names. A "base" clip is the
# uploaded photos and videos cut on downbeats with no overlay.
TEMPLATE_MAP = {
    "pov_lyrics": "pov_lyrics",
    "photo_dump": "photo_dump",
    "drop_transition": "drop_transition",
    "karaoke": "karaoke",
    "behind_the_scenes": "behind_the_scenes",
    "base": "behind_the_scenes",
}

# (stage, progress at start, progress at end, seconds it usually takes)
STAGES = {
    "analyzing": (5, 30, 30.0),
    "rendering": (30, 85, 30.0),
    "generating_copy": (85, 99, 5.0),
}

Tick = Callable[[], None]


def storage_dir() -> Path:
    return Path(os.environ.get("STORAGE_DIR") or REPO_ROOT / "storage").resolve()


def uv_bin() -> str:
    uv = os.environ.get("OFFBEAT_UV") or shutil.which("uv")
    if not uv:
        raise RuntimeError("uv not found: install it or set OFFBEAT_UV")
    return uv


def lyrics_enabled() -> bool:
    return os.environ.get("OFFBEAT_LYRICS", "1") not in ("0", "false", "no")


class StageError(RuntimeError):
    pass


def run_stage(cmd: list[str], log: Path, tick: Tick, cwd: Path | None = None) -> str:
    """Run `cmd`, calling `tick` twice a second; return stdout, raise with the log tail."""
    out_path = log.with_suffix(".out")
    with open(out_path, "wb") as out, open(log, "wb") as err:
        proc = subprocess.Popen(cmd, stdout=out, stderr=err, cwd=cwd)
        while proc.poll() is None:
            tick()
            time.sleep(0.5)
    if proc.returncode != 0:
        tail = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-5:]
        raise StageError(f"{log.stem} failed: " + " | ".join(tail))
    return out_path.read_text(encoding="utf-8", errors="replace")


def analyze_track(audio: Path, out: Path, tick: Tick) -> dict:
    """Run the audio area's CLI and return the audio_analysis JSON."""
    cmd = [uv_bin(), "run", "--directory", str(AUDIO_DIR)]
    if lyrics_enabled():
        cmd += ["--extra", "lyrics"]
    cmd += ["python", "-m", "offbeat_audio", str(audio), "-o", str(out)]
    if not lyrics_enabled():
        cmd.append("--no-lyrics")
    run_stage(cmd, out.parent / "audio.log", tick)
    return json.loads(out.read_text(encoding="utf-8"))


def render_clips(analysis: Path, audio: Path, media: list[Path], out_dir: Path, tick: Tick) -> dict:
    """Run the render area's batch CLI and return its summary (`clips`, `rendered`, ...)."""
    cmd = [uv_bin(), "run", "--directory", str(RENDER_DIR), "python", "-m", "offbeat_render"]
    cmd += [str(analysis), str(audio), *map(str, media), "-o", str(out_dir), "--batch"]
    stdout = run_stage(cmd, out_dir.parent / "render.log", tick)
    return json.loads(stdout)


@dataclass
class Job:
    id: str
    dir: Path
    audio: Path
    media: list[Path]
    artist_name: str | None = None
    track_title: str | None = None
    status: str = "queued"
    progress: int = 0
    error: str | None = None
    clips: list[dict] = field(default_factory=list)
    calendar: list[dict] = field(default_factory=list)
    # clip id -> (start, end) seconds in the track, for the copy prompt
    windows: dict[str, tuple[float, float]] = field(default_factory=dict)
    stage_started: float = 0.0


def eased(stage: str, elapsed: float) -> int:
    """Progress inside a stage: climbs fast, then slows down, never reaches the end."""
    lo, hi, typical = STAGES[stage]
    return lo + math.floor((hi - lo) * 0.95 * (1 - math.exp(-elapsed / typical)))


class Pipeline:
    def __init__(self, root: Path | None = None, max_jobs: int | None = None) -> None:
        self.root = root or storage_dir()
        self.jobs: dict[str, Job] = {}
        self.clip_paths: dict[str, Path] = {}
        self.lock = threading.Lock()
        workers = max_jobs or int(os.environ.get("OFFBEAT_MAX_JOBS") or 1)
        self.pool = ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="job")

    # -- creating jobs -------------------------------------------------------

    def create(
        self,
        audio: tuple[str, BinaryIO],
        media: list[tuple[str, BinaryIO]],
        artist_name: str | None = None,
        track_title: str | None = None,
    ) -> Job:
        """Save the uploads under a new job folder and queue the job."""
        job_id = f"job_{secrets.token_hex(6)}"
        job_dir = self.root / "jobs" / job_id
        inputs = job_dir / "input"
        inputs.mkdir(parents=True)
        audio_path = save(audio[1], inputs / f"track{Path(audio[0]).suffix.lower()}")
        media_paths = [
            save(f, inputs / f"media_{i:02d}{Path(name).suffix.lower()}")
            for i, (name, f) in enumerate(media, start=1)
        ]
        job = Job(job_id, job_dir, audio_path, media_paths, artist_name, track_title)
        with self.lock:
            self.jobs[job_id] = job
        self.pool.submit(self.run, job)
        return job

    # -- running jobs --------------------------------------------------------

    def set_stage(self, job: Job, stage: str) -> None:
        with self.lock:
            job.status = stage
            job.progress = max(job.progress, STAGES[stage][0])
            job.stage_started = time.monotonic()

    def ticker(self, job: Job) -> Tick:
        def tick() -> None:
            with self.lock:
                p = eased(job.status, time.monotonic() - job.stage_started)
                job.progress = max(job.progress, p)

        return tick

    def run(self, job: Job) -> None:
        try:
            self.set_stage(job, "analyzing")
            # photos and videos are framed while the audio is analysed
            framing = faces.start(job.media, job.dir / "framed")
            analysis_path = job.dir / "analysis.json"
            analysis = analyze_track(job.audio, analysis_path, self.ticker(job))

            self.set_stage(job, "rendering")
            tick = self.ticker(job)
            media = framing.result(tick)
            clips_dir = job.dir / "clips"
            result = render_clips(analysis_path, job.audio, media, clips_dir, tick)
            clips = self.collect_clips(job, result)
            if not clips:
                errors = {c.get("error") for c in result.get("clips", []) if c.get("error")}
                raise StageError("no clip rendered: " + "; ".join(sorted(errors))[:500])

            self.set_stage(job, "generating_copy")
            copy = copywriting.write_copy(
                clips,
                analysis,
                artist_name=job.artist_name,
                track_title=job.track_title,
                windows=job.windows,
            )
            with self.lock:
                for clip in clips:
                    clip.update(copy["clips"][clip["id"]])
                job.clips = clips
                job.calendar = copy["calendar"]
                job.status = "done"
                job.progress = 100
        except Exception as e:  # any failure ends the job as `failed` with a message
            with self.lock:
                job.status = "failed"
                job.error = str(e) or type(e).__name__

    def collect_clips(self, job: Job, result: dict) -> list[dict]:
        """Rendered clips in contract shape (copy still empty), registered for streaming."""
        clips = []
        for item in result.get("clips", []):
            path = item.get("path")
            if not path or not Path(path).is_file():
                continue
            clip_id = f"{job.id}_c{len(clips) + 1:02d}"
            with self.lock:
                self.clip_paths[clip_id] = Path(path)
            if item.get("start") is not None and item.get("end") is not None:
                job.windows[clip_id] = (float(item["start"]), float(item["end"]))
            clips.append(
                {
                    "id": clip_id,
                    "template": TEMPLATE_MAP.get(item.get("template"), "behind_the_scenes"),
                    "url": f"/clips/{clip_id}",
                    "duration_sec": round(float(item.get("duration_sec") or 0), 2),
                    "caption": "",
                    "hashtags": [],
                }
            )
        return clips

    # -- reading jobs --------------------------------------------------------

    def get(self, job_id: str) -> Job | None:
        with self.lock:
            return self.jobs.get(job_id)

    def status(self, job: Job) -> dict:
        with self.lock:
            done = job.status == "done"
            return {
                "id": job.id,
                "status": job.status,
                "progress": job.progress,
                "error": job.error,
                "clips": [dict(c) for c in job.clips] if done else [],
                "calendar": [dict(e) for e in job.calendar] if done else [],
                "export_zip_url": f"/jobs/{job.id}/export" if done else None,
            }

    def clip_path(self, clip_id: str) -> Path | None:
        with self.lock:
            return self.clip_paths.get(clip_id)


def save(src: BinaryIO, dest: Path) -> Path:
    with open(dest, "wb") as out:
        shutil.copyfileobj(src, out, length=1024 * 1024)
    return dest
