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

import inspect
import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from offbeat_render import people
from offbeat_render.media import Placement, pick_shots, probe_duration
from offbeat_render.pipeline import (
    HEIGHT,
    WIDTH,
    ClipPlan,
    Shot,
    _ffmpeg,
    is_image,
    plan_cuts,
    render_clip,
)
from offbeat_render.sync import Locator
from offbeat_render.templates import (
    behind_the_scenes,
    drop_transition,
    karaoke,
    photo_dump,
    pov_lyrics,
)

MIN_CLIPS = 10
HOOK_CLIPS = 2
POVS = [
    pov_lyrics.DEFAULT_POV,
    "POV: you finally found your summer song",
]


TEMPLATES = {
    "pov_lyrics": pov_lyrics,
    "photo_dump": photo_dump,
    "drop_transition": drop_transition,
    "karaoke": karaoke,
    "behind_the_scenes": behind_the_scenes,
}


@dataclass(frozen=True)
class ClipJob:
    """One clip to render: template name, output file stem and template options."""

    name: str
    template: str
    options: dict = field(default_factory=dict)


def plan_job(job: ClipJob, analysis: dict) -> ClipPlan:
    """The cuts `job` will render with, without rendering it."""
    if job.template == "base":
        return plan_cuts(analysis["downbeats"], **job.options)
    module = TEMPLATES[job.template]
    params = inspect.signature(module.plan).parameters
    opts = {k: v for k, v in job.options.items() if k in params}
    planned = module.plan(analysis, **opts)
    return planned.clip if job.template == "drop_transition" else planned


def _hook_share(plan: ClipPlan, hook: dict | None) -> float:
    """Fraction of the clip that lies inside the hook."""
    if not hook:
        return 0.0
    overlap = min(plan.end, float(hook["end"])) - max(plan.start, float(hook["start"]))
    return max(0.0, overlap) / max(plan.end - plan.start, 1e-6)


def _anchors(analysis: dict) -> dict[str, list[float]]:
    """Candidate start times per kind of material, from the sections, lyrics and drops."""
    hook = analysis.get("hook") or None
    sections = sorted(analysis.get("sections") or [], key=lambda s: s["start"])
    lyrics = sorted(ly["start"] for ly in analysis.get("lyrics") or [])

    def on_hook(s: dict) -> bool:
        return bool(hook) and s["start"] < hook["end"] and s["end"] > hook["start"]

    def lyric(s: dict) -> float:
        """First lyric sung in the section, else the section start."""
        inside = [t for t in lyrics if s["start"] <= t < s["end"]]
        return float(inside[0] if inside else s["start"])

    def label(*names: str) -> list[dict]:
        return [s for s in sections if s.get("label") in names]

    choruses = [s for s in label("chorus", "drop") if not on_hook(s)]
    verses = label("verse")
    middle = label("pre_chorus", "bridge")
    edges = label("intro", "outro")
    drops = [float(t) for t in analysis.get("drops") or []]
    drops += [float(s["start"]) for s in label("drop")]
    drops += [float(s["start"]) for s in choruses + [s for s in label("chorus") if on_hook(s)]]
    return {
        "hook": [pov_lyrics.clip_start(analysis)] if hook or lyrics else [],
        "chorus": [float(s["start"]) for s in choruses] + ([float(hook["start"])] if hook else []),
        "chorus_lyric": [lyric(s) for s in choruses],
        "verse": [float(s["start"]) for s in verses],
        "verse_lyric": [lyric(s) for s in reversed(verses)],
        "middle": [float(s["start"]) for s in middle],
        "middle_lyric": [lyric(s) for s in middle],
        "edges": [float(s["start"]) for s in edges],
        "drop": drops,
        "sections": [float(s["start"]) for s in sections],
    }


# (name, template, fixed options, anchor option, anchor kinds in order of preference),
# listed in the order they pick: the clips with the most specific needs go first
SLOTS = [
    ("01_pov_lyrics", "pov_lyrics", {"target_len": 12.0, "pov": POVS[0]}, "start", ["hook"]),
    (
        "07_karaoke",
        "karaoke",
        {"target_len": 12.0},
        "start",
        ["chorus_lyric", "middle_lyric", "verse_lyric", "hook"],
    ),
    ("03_drop_transition", "drop_transition", {"target_len": 12.0}, "drop", ["drop"]),
    (
        "06_drop_transition",
        "drop_transition",
        {"target_len": 16.0, "build": 10.0},
        "drop",
        ["drop"],
    ),
    (
        "08_behind_the_scenes",
        "behind_the_scenes",
        {"target_len": 12.0},
        "start",
        ["verse", "edges", "middle"],
    ),
    (
        "02_photo_dump",
        "photo_dump",
        {"target_len": 10.0, "beats_per_photo": 1},
        "start",
        ["chorus", "middle"],
    ),
    (
        "04_pov_lyrics",
        "pov_lyrics",
        {"target_len": 16.0, "pov": POVS[1]},
        "start",
        ["verse_lyric", "middle_lyric", "chorus_lyric"],
    ),
    (
        "05_photo_dump",
        "photo_dump",
        {"target_len": 15.0, "beats_per_photo": 2},
        "start",
        ["middle", "edges", "verse", "chorus"],
    ),
]


def default_jobs(analysis: dict, count: int = MIN_CLIPS) -> list[ClipJob]:
    """At least `count` clips, each starting on a different downbeat of the song.

    Every clip gets its own part of the track: the hook, the other choruses, the
    drops, verses, pre-chorus or bridge, then evenly spread downbeats. Each pick is
    checked against the real plan, so no two clips start on the same downbeat and
    at most `HOOK_CLIPS` clips spend most of their length on the hook.
    """
    anchors = _anchors(analysis)
    hook = analysis.get("hook") or None
    bars = sorted(set(analysis["downbeats"]))
    starts: list[float] = []
    drops: list[float] = []
    on_hook = 0

    def spread() -> list[float]:
        """Downbeats, the ones farthest from every start taken so far first."""
        if not starts:
            return bars[:: max(1, len(bars) // count)]
        return sorted(bars, key=lambda t: -min(abs(t - s) for s in starts))

    def take(job: ClipJob, anchor: str | None, times: list[float]) -> ClipJob | None:
        nonlocal on_hook
        for t in [*times, *spread()]:
            if anchor == "drop" and any(abs(t - d) < 1e-6 for d in drops):
                continue  # the other drop clip already builds into this one
            cand = ClipJob(job.name, job.template, {**job.options, anchor: t}) if anchor else job
            try:
                plan = plan_job(cand, analysis)
            except ValueError:
                continue
            hooky = _hook_share(plan, hook) > 0.5
            if any(abs(plan.start - s) < 1e-6 for s in starts) or (hooky and on_hook >= HOOK_CLIPS):
                continue
            starts.append(plan.start)
            on_hook += hooky
            if anchor == "drop":
                drops.append(t)
            return cand
        return None

    picked: dict[str, ClipJob] = {}
    for name, template, options, anchor, kinds in SLOTS:
        times = [t for kind in kinds for t in anchors[kind]]
        job = take(ClipJob(name, template, options), anchor, times)
        # a track too short to give every clip its own start still gets the clip
        picked[name] = job or ClipJob(name, template, options)
    jobs = sorted(picked.values(), key=lambda j: j.name)

    # fill up with base clips cut on downbeats, each starting on a bar nobody else uses
    k = len(jobs)
    tries = 0
    while len(jobs) < count and tries < count:
        tries += 1
        k += 1
        opts = {"target_len": 8.0 + 4 * (k % 3), "bars_per_cut": 1 + k % 2}
        job = take(ClipJob(f"{k:02d}_base", "base", opts), "start", anchors["sections"])
        if job is not None:
            jobs.append(job)
    return jobs


def render_job(
    job: ClipJob,
    analysis: dict,
    audio: Path,
    media: list[Path],
    out: Path,
    threads: int | None = None,
    fontfile: Path | None = None,
) -> dict:
    """Render one clip of the batch with its template."""
    o = job.options
    # only the templates with on-screen text take a font
    text = {"threads": threads, "fontfile": fontfile}
    if job.template == "pov_lyrics":
        return pov_lyrics.render(analysis, audio, media, out, **text, **o)
    if job.template == "photo_dump":
        return photo_dump.render(analysis, audio, media, out, threads=threads, **o)
    if job.template == "drop_transition":
        return drop_transition.render(analysis, audio, media, out, threads=threads, **o)
    if job.template == "karaoke":
        return karaoke.render(analysis, audio, media, out, **text, **o)
    if job.template == "behind_the_scenes":
        return behind_the_scenes.render(analysis, audio, media, out, **text, **o)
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


def placement(
    analysis: dict,
    audio: Path | None,
    videos: list[Path],
    others: set[Path],
    pool: ThreadPoolExecutor,
) -> Placement:
    """Where each video sits in the song (from its sound), its tag, who is in it and when
    someone sings.

    OFFBEAT_SYNC=0 turns the sound matching off, OFFBEAT_PEOPLE=0 the people.
    """
    vocals = [(float(ly["start"]), float(ly["end"])) for ly in analysis.get("lyrics") or []]
    # who is where: decoding each video once runs while the sound is matched
    scans = pool.map(people.scan, videos)
    sync: dict[Path, float] = {}
    if audio is not None and videos and os.environ.get("OFFBEAT_SYNC", "1") != "0":
        locator = Locator(audio)
        for path, at in zip(videos, pool.map(locator.locate, videos), strict=True):
            if at is not None:
                sync[path] = at
    found = {v: p for v, p in zip(videos, scans, strict=True) if p is not None}
    return Placement(
        sync=sync, others=others & set(videos), vocals=vocals, people=found, hot=hot_parts(analysis)
    )


def hot_parts(analysis: dict) -> list[tuple[float, float]]:
    """Song-time ranges of the choruses, drops and the hook."""
    parts = [
        (float(s["start"]), float(s["end"]))
        for s in analysis.get("sections") or []
        if s.get("label") in ("chorus", "drop")
    ]
    hook = analysis.get("hook") or None
    if hook:
        parts.append((float(hook["start"]), float(hook["end"])))
    return sorted(parts)


def plan_shots(
    jobs: list[ClipJob],
    analysis: dict,
    media: list[Path],
    pool: ThreadPoolExecutor,
    audio: Path | None = None,
    others: set[Path] | None = None,
) -> dict[str, list[Shot]]:
    """Each job's shot for every segment (see `media.pick_shots`), by job name.

    With `audio`, videos whose sound is found in the track play in sync with it.
    `others` are the videos tagged as not showing the artist.
    A job whose plan fails is left out; it renders with `media` and reports its error.
    """
    videos = [m for m in media if not is_image(m)]
    lengths = pool.map(probe_duration, videos)
    place = placement(analysis, audio, videos, others or set(), pool)
    durations = dict(zip(videos, lengths, strict=True))
    clips = []
    for job in jobs:
        try:
            plan = plan_job(job, analysis)
        except (ValueError, KeyError):
            continue
        clips.append((job.name, job.template, plan.segment_frames, plan.start))
    return pick_shots(clips, media, durations, placement=place)


def read_tags(tags: dict | None, media: list[Path]) -> set[Path]:
    """Uploads tagged as showing someone other than the artist.

    `tags` follows contracts/media_tags.schema.json; files are matched by name.
    Untagged files, and any value but "other", count as the artist.
    """
    entries = (tags or {}).get("media") or {}
    return {
        m
        for m in media
        if isinstance(entries.get(m.name), dict) and entries[m.name].get("subject") == "other"
    }


def original(path: Path) -> Path:
    """The API's original upload of a video it framed to 9:16, if render can use it.

    The API frames uploads into `<job>/[attempt_N/]framed/<name>` and keeps them
    as `<job>/input/<name>`. The framed copy holds only the singer and the first
    minute; the original holds the whole band and the whole song, and render
    finds the people in it itself (people.py). Anything else, or an original
    that is not wide, is used as given.
    """
    path = Path(path)
    if is_image(path) or path.parent.name != "framed":
        return path
    for job_dir in (path.parent.parent, path.parent.parent.parent):
        candidate = job_dir / "input" / path.name
        if candidate.is_file():
            size = people.video_size(candidate)
            if size and size[0] / size[1] >= people.MIN_ASPECT:
                return candidate
            return path
    return path


def render_batch(
    analysis: dict,
    audio: Path,
    media: list[Path],
    out_dir: Path,
    jobs: list[ClipJob] | None = None,
    workers: int | None = None,
    fontfile: Path | None = None,
    tags: dict | None = None,
) -> dict:
    """Render every job in parallel into `out_dir` and return per-clip summaries.

    `tags` is the optional media tags file (contracts/media_tags.schema.json).
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs = default_jobs(analysis) if jobs is None else jobs
    workers = max(1, min(workers or default_workers(), len(jobs) or 1))
    threads = max(1, (os.cpu_count() or 1) // workers)

    def run(job: ClipJob, media: list[Path | Shot]) -> dict:
        t0 = time.perf_counter()
        try:
            result = render_job(
                job, analysis, audio, media, out_dir / f"{job.name}.mp4", threads, fontfile
            )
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
        media = [original(Path(m)) for m in media]
        others = read_tags(tags, media)  # by name, before photos get their prescaled copies
        media = prepare_media(media, Path(tmp), pool)
        shots = plan_shots(jobs, analysis, media, pool, Path(audio), others)
        clips = list(pool.map(lambda job: run(job, shots.get(job.name) or media), jobs))
    return {
        "clips": clips,
        "rendered": sum("path" in c for c in clips),
        "failed": sum("error" in c for c in clips),
        "workers": workers,
        "threads_per_clip": threads,
        "render_sec": round(time.perf_counter() - t0, 2),
    }
