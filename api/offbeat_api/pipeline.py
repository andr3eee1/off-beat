"""Real pipeline: upload -> audio analysis -> render -> copy.

Each job gets a folder under STORAGE_DIR (default `storage/` at the repo root,
gitignored) with the uploads, `analysis.json` and the rendered clips. Audio and
render are separate uv projects with their own dependencies, so each stage runs
as `uv run --directory <area> python -m <package> ...` in a subprocess. Jobs run
on a small thread pool (OFFBEAT_MAX_JOBS, default 1) so two renders never fight
over the CPU.

`job.json` in the job's folder keeps its state, so jobs survive a restart: finished
ones answer as before, and an interrupted one continues when someone asks for it.
Waiting to be asked keeps a forgotten job from taking the CPU from a new upload.

Settings (env):
- STORAGE_DIR: where job folders go.
- OFFBEAT_MAX_JOBS: jobs processed at the same time (default 1).
- OFFBEAT_LYRICS: "0" skips Whisper (faster, but no lyric text in clips).
- OFFBEAT_FACES: "0" skips keeping the artist's face in frame (see framing.py).
- OFFBEAT_PHOTOS: "0" keeps blurred, dark and repeated photos (see photos.py).
- OFFBEAT_UV: path to the uv binary (default: `uv` on PATH).
"""

from __future__ import annotations

import json
import logging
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

from . import copywriting, framing, joblog, photos
from .jobstore import MAX_ATTEMPTS as MAX_ATTEMPTS
from .jobstore import Cancelled, JobStore, Tracked, feed, read_saved, saved

log = logger = logging.getLogger(__name__)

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
    started = time.monotonic()
    logger.info("running %s", subprocess.list2cmdline(cmd))
    with open(out_path, "wb") as out, open(log, "wb") as err:
        env = joblog.env_without_secrets()
        proc = subprocess.Popen(cmd, stdout=out, stderr=err, cwd=cwd, env=env)
        while proc.poll() is None:
            tick()
            time.sleep(0.5)
    took = time.monotonic() - started
    logger.info("%s ended with code %d after %.1f s", log.stem, proc.returncode, took)
    if proc.returncode != 0:
        tail = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-5:]
        raise StageError(f"{log.stem} failed: " + " | ".join(tail))
    return out_path.read_text(encoding="utf-8", errors="replace")


def analyze_track(audio: Path, out: Path, tick: Tick, lyrics: bool = True) -> dict:
    """Run the audio area's CLI and return the audio_analysis JSON.

    Without `lyrics` Whisper does not run at all, which is most of the time it takes."""
    lyrics = lyrics and lyrics_enabled()
    cmd = [uv_bin(), "run", "--directory", str(AUDIO_DIR)]
    if lyrics:
        cmd += ["--extra", "lyrics"]
    cmd += ["python", "-m", "offbeat_audio", str(audio), "-o", str(out)]
    if not lyrics:
        cmd.append("--no-lyrics")
    run_stage(cmd, out.parent / "audio.log", tick)
    return json.loads(out.read_text(encoding="utf-8"))


def render_clips(
    analysis: Path,
    audio: Path,
    media: list[Path],
    out_dir: Path,
    tick: Tick,
    tags: Path,
    poster: Path | None = None,
    subtitles: bool = True,
) -> dict:
    """Run the render area's batch CLI and return its summary (`clips`, `rendered`, ...).

    `tags` says who each upload shows and where the views of its band members are
    (contracts/media_tags.schema.json). Every clip ends on the `poster`, if there is one.
    Without `subtitles` no clip has lyric text.
    """
    cmd = [uv_bin(), "run", "--directory", str(RENDER_DIR), "python", "-m", "offbeat_render"]
    cmd += [str(analysis), str(audio), *map(str, media), "-o", str(out_dir), "--batch"]
    cmd += ["--media-tags", str(tags)]
    if poster:
        cmd += ["--poster", str(poster)]
    if not subtitles:
        cmd.append("--no-subtitles")
    stdout = run_stage(cmd, out_dir.parent / "render.log", tick)
    return json.loads(stdout)


@dataclass
class Job(Tracked):
    id: str
    dir: Path
    audio: Path
    media: list[Path]
    artist_name: str | None = None
    track_title: str | None = None
    poster: Path | None = None  # shown at the end of every clip, never as a shot
    subtitles: bool = True  # off: the lyrics are not even looked for
    clips: list[dict] = field(default_factory=list)
    calendar: list[dict] = field(default_factory=list)
    # clip id -> (start, end) seconds in the track, for the copy prompt
    windows: dict[str, tuple[float, float]] = field(default_factory=dict)
    analysis: Path | None = None  # set once the audio is analysed

    @property
    def work(self) -> Path:
        """Where this attempt writes. A new one after each restart: ffmpeg or Whisper
        from before may still be running and writing to the old place."""
        return self.dir if self.attempt == 1 else self.dir / f"attempt_{self.attempt}"


def eased(stage: str, elapsed: float) -> int:
    """Progress inside a stage: climbs fast, then slows down, never reaches the end."""
    lo, hi, typical = STAGES[stage]
    return lo + math.floor((hi - lo) * 0.95 * (1 - math.exp(-elapsed / typical)))


class Pipeline(JobStore):
    state_file = "job.json"
    gave_up = "the server kept stopping during this job, please upload it again"

    def __init__(self, root: Path | None = None, max_jobs: int | None = None) -> None:
        self.root = root or storage_dir()
        self.jobs: dict[str, Job] = {}
        self.clip_paths: dict[str, Path] = {}
        self.lock = threading.Lock()
        self.workers = max(1, max_jobs or int(os.environ.get("OFFBEAT_MAX_JOBS") or 1))
        self.pool = ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="job")
        self.load_jobs()

    # -- creating jobs -------------------------------------------------------

    def create(
        self,
        audio: tuple[str, BinaryIO],
        media: list[tuple[str, BinaryIO]],
        artist_name: str | None = None,
        track_title: str | None = None,
        poster: tuple[str, BinaryIO] | None = None,
        subtitles: bool = True,
        owner: dict | None = None,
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
        poster_path = None
        if poster:
            poster_path = save(poster[1], inputs / f"poster{Path(poster[0]).suffix.lower()}")
        job = Job(job_id, job_dir, audio_path, media_paths, artist_name, track_title, poster_path)
        job.subtitles, job.owner = subtitles, owner
        with self.lock:
            self.jobs[job_id] = job
        self.save_job(job)
        with joblog.about(job):
            names = [audio[0], *(name for name, _ in media), *([poster[0]] if poster else [])]
            files = [audio_path, *media_paths, *([poster_path] if poster_path else [])]
            for name, path in zip(names, files, strict=True):
                log.info("%s is %r, %.1f MB", path.name, name, path.stat().st_size / 1e6)
            log.info("subtitles %s", "on" if subtitles else "off")
        self.submit(job)
        return job

    # -- shared with the matches, see jobstore.py ------------------------------

    def records(self) -> dict[str, Job]:
        return self.jobs

    def save_state(self, job: Job) -> None:
        self.save_job(job)

    def first_stage(self, job: Job) -> str:
        return "rendering" if job.analysis else "analyzing"

    def forget_results(self, job: Job) -> None:
        job.clips, job.calendar, job.windows = [], [], {}
        for clip_id in [c for c in self.clip_paths if c.startswith(f"{job.id}_")]:
            del self.clip_paths[clip_id]

    # -- keeping jobs on disk ------------------------------------------------

    def save_job(self, job: Job) -> None:
        """Write job.json. A full disk must not fail a job that is otherwise fine."""

        def inside(path: Path) -> str:  # relative, so the storage folder can be moved
            return path.relative_to(job.dir).as_posix()

        with self.lock:
            if self.jobs.get(job.id) is not job:  # deleted meanwhile
                return
            state = {
                **saved(job),
                "id": job.id,
                "audio": inside(job.audio),
                "media": [inside(m) for m in job.media],
                "artist_name": job.artist_name,
                "track_title": job.track_title,
                "poster": inside(job.poster) if job.poster else None,
                "subtitles": job.subtitles,
                "analysis": inside(job.analysis) if job.analysis else None,
                "clips": job.clips,
                "calendar": job.calendar,
                "windows": job.windows,
                "files": {c["id"]: inside(self.clip_paths[c["id"]]) for c in job.clips},
            }
        try:
            tmp = job.dir / "job.json.tmp"
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(job.dir / "job.json")
        except OSError as e:
            log.warning("%s: could not save its state: %s", job.id, e)

    def load_jobs(self) -> None:
        for path in sorted(self.root.glob("jobs/*/job.json")):
            try:
                job, files = read_job(path)
            except Exception as e:
                log.warning("skipping the job in %s: %s", path.parent.name, e)
                continue
            self.jobs[job.id] = job
            self.clip_paths.update(files)

    # -- running jobs --------------------------------------------------------

    def set_stage(self, job: Job, stage: str) -> None:
        self.enter(job, stage, STAGES[stage][0])

    def ticker(self, job: Job) -> Tick:
        def tick() -> None:
            with self.lock:
                p = eased(job.status, time.monotonic() - job.stage_started)
                moved = p > job.progress
                job.progress = max(job.progress, p)
            if moved:
                feed.publish(self, job)

        return tick

    def run(self, job: Job) -> None:
        try:
            job.work.mkdir(parents=True, exist_ok=True)
            # photos and videos are framed while the audio is analysed
            framed = framing.start(photos.pick(job.media), job.work / "framed")
            if job.analysis is None:
                self.set_stage(job, "analyzing")
                out = job.work / "analysis.json"
                analyze_track(job.audio, out, self.ticker(job), job.subtitles)
                job.analysis = job.work / "analysis.json"
            analysis = json.loads(job.analysis.read_text(encoding="utf-8"))
            if job.subtitles and lyrics_enabled() and not analysis.get("lyrics"):
                log.warning("%s: no lyrics found, see audio.log if the song has any", job.id)

            self.set_stage(job, "rendering")
            tick = self.ticker(job)
            media = framed.result(tick)
            tags = job.work / "media_tags.json"
            tags.write_text(json.dumps(framed.tags(media, job.work), indent=1), encoding="utf-8")
            out = job.work / "clips"
            result = render_clips(
                job.analysis, job.audio, media, out, tick, tags, job.poster, job.subtitles
            )
            for c in result.get("clips", []):
                if c.get("error"):
                    log.warning("%s: clip %s failed: %s", job.id, c.get("name"), c["error"][-300:])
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
                self.stop_if_cancelled(job)
                for clip in clips:
                    clip.update(copy["clips"][clip["id"]])
                job.clips = clips
                job.calendar = copy["calendar"]
                self.end(job, "done")
        except Exception as e:  # any failure ends the job as `failed` with a message
            with self.lock:
                self.end(job, "failed", str(e) or type(e).__name__)
            log.warning("%s failed: %s", job.id, e, exc_info=not isinstance(e, Cancelled))
        self.save_job(job)
        feed.publish(self, job)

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
            job = self.jobs.get(job_id)
            resume = job is not None and job.interrupted
            if resume:
                job.interrupted = False
        if resume:
            self.resume(job)
        return job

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


def read_job(path: Path) -> tuple[Job, dict[str, Path]]:
    """The job saved in a job.json and the files of its clips."""
    state = json.loads(path.read_text(encoding="utf-8"))
    folder = path.parent
    files = {clip_id: folder / name for clip_id, name in state["files"].items()}
    missing = [f.name for f in files.values() if not f.is_file()]
    if missing:
        raise FileNotFoundError(f"clips are gone: {missing}")
    job = Job(
        id=state["id"],
        dir=folder,
        audio=folder / state["audio"],
        media=[folder / m for m in state["media"]],
        artist_name=state["artist_name"],
        track_title=state["track_title"],
        # older jobs have no poster and no subtitles field
        poster=folder / state["poster"] if state.get("poster") else None,
        subtitles=state.get("subtitles", True),
        clips=state["clips"],
        calendar=state["calendar"],
        windows={k: tuple(v) for k, v in state["windows"].items()},
        analysis=folder / state["analysis"] if state["analysis"] else None,
        **read_saved(state, path),
    )
    return job, files


def save(src: BinaryIO, dest: Path) -> Path:
    with open(dest, "wb") as out:
        shutil.copyfileobj(src, out, length=1024 * 1024)
    return dest
