"""Render a job's clips in parallel.

1. Plan every clip (planner.py picks the default 10+).
2. Prepare the footage once for all clips: photos scaled to 1080x1920, videos
   loaded as takes with their member views and scenes (footage.py), and placed
   in the song from their sound (sync.py). All of it runs on the pool.
3. Pick every clip's shots together, so usage is balanced over the job (shots.py).
   photo_dump also shows screenshots of the song's key moments (hook, choruses,
   drops) from the videos, on the artist or the whole frame (`key_shots`), and
   any video shot it still picks becomes a still. All grabbed once per job on the pool.
   With a poster, each clip's last segment is the poster instead (never a shot).
4. Render the clips at the same time. ffmpeg does the work in its own process,
   so a thread pool keeps every core busy; each ffmpeg gets `cpu_count / workers` (rounded up)
   threads, so the clips share the CPU instead of fighting over it.

One clip failing does not stop the others: its entry has an `error` instead of a `path`.
"""

from __future__ import annotations

import itertools
import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from offbeat_render import footage, templates
from offbeat_render.ffmpeg import Shot, compose_poster, ffmpeg_exe, grab_still
from offbeat_render.planner import ClipJob, default_jobs, plan_job
from offbeat_render.shots import STILLS, ClipRequest, Song, key_shots, pick_shots, stills
from offbeat_render.sync import Locator
from offbeat_render.timeline import HEIGHT, WIDTH


def default_workers() -> int:
    # measured on 8 cores: about half the cores beats one clip per core; the clips
    # stop competing for memory bandwidth and x264 still scales to 2 threads. One
    # more than half: 10 clips run as two full rounds of 5 instead of 4 + 4 + 2
    # with half the machine idle in the last (18-20 s clips: 56 s against 58 s)
    return max(1, (os.cpu_count() or 2) // 2 + 1)


def prescale_photo(src: Path, out: Path) -> Path:
    """Scale and crop a photo to exactly 1080x1920 once, so no clip decodes the full-size file."""
    fit = f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT}"
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src)]
    cmd += ["-vf", fit, "-frames:v", "1", "-q:v", "2", str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed on {src}: {proc.stderr.strip()}")
    return out


def prepare(
    media: list[Path],
    audio: Path | None,
    tags: dict | None,
    tags_dir: Path | None,
    workdir: Path,
    pool: ThreadPoolExecutor,
) -> tuple[list[Path], list[footage.Take]]:
    """(scaled photos, takes) for the job.

    OFFBEAT_SYNC=0 skips placing videos in the song from their sound.
    """
    photos, videos = footage.split_media(media)
    scaled = pool.map(
        lambda ip: prescale_photo(ip[1], workdir / f"photo{ip[0]:03d}.jpg"), enumerate(photos)
    )
    takes = pool.map(lambda v: footage.load([v], tags, tags_dir)[0], videos)
    places: list[float | None] = [None] * len(videos)
    if audio is not None and videos and os.environ.get("OFFBEAT_SYNC", "1") != "0":
        locator = Locator(audio)
        places = list(pool.map(locator.locate, videos))
    takes = list(takes)
    for take, at in zip(takes, places, strict=True):
        take.sync = at
    return list(scaled), takes


def render_jobs(
    analysis: dict,
    audio: Path,
    media: list[Path],
    jobs: list[ClipJob],
    outputs: dict[str, Path],
    workers: int | None = None,
    fontfile: Path | None = None,
    tags: dict | None = None,
    tags_dir: Path | None = None,
    poster: Path | None = None,
) -> list[dict]:
    """Render each job to `outputs[job.name]`; one summary per job, in order.

    With a `poster` (image), every clip ends on it (see `templates.with_poster`).
    """
    workers = max(1, min(workers or default_workers(), len(jobs) or 1))
    threads = max(1, -(-(os.cpu_count() or 1) // workers))  # rounded up: no core idles
    clips: dict[str, templates.Clip] = {}
    errors: dict[str, str] = {}
    for job in jobs:
        try:
            clips[job.name] = plan_job(job, analysis)
            if poster is not None:
                clips[job.name] = templates.with_poster(clips[job.name], analysis)
        except (ValueError, KeyError) as e:
            errors[job.name] = str(e)

    def run(job: ClipJob, shots: list) -> dict:
        t0 = time.perf_counter()
        if job.name in errors:
            result = {"template": job.template, "error": errors[job.name]}
        else:
            try:
                result = templates.render(
                    clips[job.name], audio, shots, outputs[job.name], threads, fontfile
                )
            except (ValueError, RuntimeError) as e:
                result = {"template": job.template, "error": str(e)}
        result["name"] = job.name
        result["render_sec"] = round(time.perf_counter() - t0, 2)
        return result

    with (
        tempfile.TemporaryDirectory(prefix="offbeat_media_") as tmp,
        ThreadPoolExecutor(max_workers=workers) as pool,
    ):
        photos, takes = prepare(media, Path(audio), tags, tags_dir, Path(tmp), pool)
        closing = compose_poster(Path(poster), Path(tmp) / "poster.jpg") if poster else None
        requests = [
            ClipRequest(
                name,
                c.template,
                c.plan.segment_frames[:-1] if c.poster else c.plan.segment_frames,
                c.plan.start,
                poster=c.poster,
            )
            for name, c in clips.items()
        ]
        song = Song.from_analysis(analysis)
        grabbed = itertools.count()
        key = []
        if any(c.template in STILLS for c in clips.values()):
            # screenshots of the song's key moments join photo_dump's photos
            key = list(
                pool.map(
                    lambda s: grab_still(s, Path(tmp) / f"key{next(grabbed):03d}.jpg"),
                    key_shots(takes, song),
                )
            )
        shots = pick_shots(requests, photos, takes, song, key_stills=key)
        shots = stills(
            shots,
            {name: c.template for name, c in clips.items()},
            lambda s: grab_still(s, Path(tmp) / f"still{next(grabbed):03d}.jpg"),
            pool.map,
        )
        fallback = [*photos, *(t.path for t in takes)]

        def shots_of(job: ClipJob) -> list:
            picked = shots.get(job.name) or fallback
            clip = clips.get(job.name)
            if closing is None or clip is None or not clip.poster:
                return picked
            n = len(clip.plan.segment_frames) - 1
            return [*(picked[k % len(picked)] for k in range(n)), Shot(closing)]

        return list(pool.map(lambda job: run(job, shots_of(job)), jobs))


def render_batch(
    analysis: dict,
    audio: Path,
    media: list[Path],
    out_dir: Path,
    jobs: list[ClipJob] | None = None,
    workers: int | None = None,
    fontfile: Path | None = None,
    tags: dict | None = None,
    tags_dir: Path | None = None,
    poster: Path | None = None,
) -> dict:
    """Render every job in parallel into `out_dir` and return per-clip summaries.

    `tags` is the media tags file (contracts/media_tags.schema.json), `tags_dir`
    the folder its view paths are relative to. With a `poster`, every clip ends on it.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs = default_jobs(analysis) if jobs is None else jobs
    workers = max(1, min(workers or default_workers(), len(jobs) or 1))
    t0 = time.perf_counter()
    outputs = {j.name: out_dir / f"{j.name}.mp4" for j in jobs}
    clips = render_jobs(
        analysis, audio, media, jobs, outputs, workers, fontfile, tags, tags_dir, poster
    )
    return {
        "clips": clips,
        "rendered": sum("path" in c for c in clips),
        "failed": sum("error" in c for c in clips),
        "workers": workers,
        "threads_per_clip": max(1, -(-(os.cpu_count() or 1) // workers)),
        "render_sec": round(time.perf_counter() - t0, 2),
        # whether the clips end on a poster: a job without one ends on a photo
        "poster": str(poster) if poster else None,
        "ending_on_poster": sum("poster_start" in c for c in clips),
    }
