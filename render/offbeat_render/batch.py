"""Render a whole job's clips in parallel.

`default_jobs` picks 10+ different clips from one analysis (every template, a
few lengths and starting points), and `render_batch` renders them at the same
time. ffmpeg does the work in its own process, so a thread pool is enough to
keep every core busy. Each ffmpeg gets `cpu_count / workers` threads, so the
clips share the CPU instead of fighting over it. Photos are scaled to 1080x1920
once up front; otherwise every segment of every clip decodes the full-size file.

One clip failing does not stop the others: its entry in the result has an
`error` instead of a `path`.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from offbeat_render.pipeline import HEIGHT, WIDTH, _ffmpeg, is_image, plan_cuts, render_clip
from offbeat_render.templates import (
    behind_the_scenes,
    drop_transition,
    karaoke,
    photo_dump,
    pov_lyrics,
)

MIN_CLIPS = 10
POVS = [
    pov_lyrics.DEFAULT_POV,
    "POV: you finally found your summer song",
]


@dataclass(frozen=True)
class ClipJob:
    """One clip to render: template name, output file stem and template options."""

    name: str
    template: str
    options: dict = field(default_factory=dict)


def _base_starts(analysis: dict) -> list[float]:
    """Start points for base clips: section starts, then evenly spread downbeats."""
    starts = [float(s["start"]) for s in analysis.get("sections") or []]
    bars = sorted(set(analysis["downbeats"]))
    starts += bars[:: max(1, len(bars) // MIN_CLIPS)]
    return starts


def default_jobs(analysis: dict, count: int = MIN_CLIPS) -> list[ClipJob]:
    """At least `count` distinct clips (if the track has enough downbeats)."""
    jobs = [
        ClipJob("01_pov_lyrics", "pov_lyrics", {"target_len": 12.0, "pov": POVS[0]}),
        ClipJob("02_photo_dump", "photo_dump", {"target_len": 10.0, "beats_per_photo": 1}),
        ClipJob("03_drop_transition", "drop_transition", {"target_len": 12.0}),
        ClipJob("04_pov_lyrics", "pov_lyrics", {"target_len": 16.0, "pov": POVS[1]}),
        ClipJob("05_photo_dump", "photo_dump", {"target_len": 15.0, "beats_per_photo": 2}),
        ClipJob("06_drop_transition", "drop_transition", {"target_len": 16.0, "build": 10.0}),
        ClipJob("07_karaoke", "karaoke", {"target_len": 12.0}),
        ClipJob("08_behind_the_scenes", "behind_the_scenes", {"target_len": 12.0}),
    ]
    # fill up with base clips cut on downbeats, each starting on a different bar
    seen: set[float] = set()
    for start in _base_starts(analysis):
        if len(jobs) >= count:
            break
        k = len(jobs) + 1
        opts = {"start": start, "target_len": 8.0 + 4 * (k % 3), "bars_per_cut": 1 + k % 2}
        try:
            plan = plan_cuts(analysis["downbeats"], **opts)
        except ValueError:
            continue
        if plan.start in seen:
            continue
        seen.add(plan.start)
        jobs.append(ClipJob(f"{k:02d}_base", "base", opts))
    return jobs


def render_job(
    job: ClipJob,
    analysis: dict,
    audio: Path,
    media: list[Path],
    out: Path,
    threads: int | None = None,
) -> dict:
    """Render one clip of the batch with its template."""
    o = job.options
    if job.template == "pov_lyrics":
        return pov_lyrics.render(analysis, audio, media, out, threads=threads, **o)
    if job.template == "photo_dump":
        return photo_dump.render(analysis, audio, media, out, threads=threads, **o)
    if job.template == "drop_transition":
        return drop_transition.render(analysis, audio, media, out, threads=threads, **o)
    if job.template == "karaoke":
        return karaoke.render(analysis, audio, media, out, threads=threads, **o)
    if job.template == "behind_the_scenes":
        return behind_the_scenes.render(analysis, audio, media, out, threads=threads, **o)
    if job.template == "base":
        plan = plan_cuts(analysis["downbeats"], **o)
        result = render_clip(plan, audio, media, out, threads=threads)
        result["template"] = "base"
        return result
    raise ValueError(f"unknown template: {job.template}")


def default_workers() -> int:
    # measured on 8 cores: half the cores beats one clip per core, the
    # clips stop competing for memory bandwidth and x264 still scales to 2 threads
    return max(1, (os.cpu_count() or 2) // 2)


def prescale_photo(src: Path, out: Path) -> Path:
    """Scale and crop a photo to exactly 1080x1920 once, so no clip decodes the full-size file."""
    fit = f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT}"
    cmd = [_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src)]
    cmd += ["-vf", fit, "-frames:v", "1", "-q:v", "2", str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed on {src}: {proc.stderr.strip()}")
    return out


def prepare_media(media: list[Path], workdir: Path, pool: ThreadPoolExecutor) -> list[Path]:
    """Pre-scaled copies of the photos (same order); videos are passed through."""

    def one(item: tuple[int, Path]) -> Path:
        i, path = item
        if not is_image(path):
            return path
        return prescale_photo(path, workdir / f"photo{i:03d}.jpg")

    return list(pool.map(one, enumerate(media)))


def render_batch(
    analysis: dict,
    audio: Path,
    media: list[Path],
    out_dir: Path,
    jobs: list[ClipJob] | None = None,
    workers: int | None = None,
) -> dict:
    """Render every job in parallel into `out_dir` and return per-clip summaries."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs = default_jobs(analysis) if jobs is None else jobs
    workers = max(1, min(workers or default_workers(), len(jobs) or 1))
    threads = max(1, (os.cpu_count() or 1) // workers)

    def run(job: ClipJob, media: list[Path]) -> dict:
        t0 = time.perf_counter()
        try:
            result = render_job(job, analysis, audio, media, out_dir / f"{job.name}.mp4", threads)
        except (ValueError, RuntimeError) as e:
            result = {"template": job.template, "error": str(e)}
        result["name"] = job.name
        result["render_sec"] = round(time.perf_counter() - t0, 2)
        return result

    t0 = time.perf_counter()
    with (
        tempfile.TemporaryDirectory(prefix="offbeat_media_") as tmp,
        ThreadPoolExecutor(max_workers=workers) as pool,
    ):
        media = prepare_media([Path(m) for m in media], Path(tmp), pool)
        clips = list(pool.map(lambda job: run(job, media), jobs))
    return {
        "clips": clips,
        "rendered": sum("path" in c for c in clips),
        "failed": sum("error" in c for c in clips),
        "workers": workers,
        "threads_per_clip": threads,
        "render_sec": round(time.perf_counter() - t0, 2),
    }
