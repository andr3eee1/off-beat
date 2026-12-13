"""The 10+ clips of a job: which template goes where in the song.

Each slot of `SLOTS` names a template and the kinds of song moments it wants
(the hook, the other choruses, the drops, verses, ...). Slots pick in order,
each from its anchors first, then from the downbeats farthest from every clip
picked so far. Every pick is checked against its real plan: no two clips start
on the same downbeat, and at most `HOOK_CLIPS` spend most of their length on
the hook. Base clips fill up to `count`, each on a bar nobody else uses.

Lyric templates (karaoke, pov_lyrics) go where the most lyric lines are sung
that no other lyric clip shows yet, so they never sit where nobody sings. A
karaoke clip with fewer than `MIN_LYRIC_LINES` lines anywhere (no lyrics, or
subtitles turned off) becomes a base clip on a chorus or verse no other clip
starts on: the job already has two photo_dumps, so that adds the most variety.
A POV clip still works without lyrics (its POV caption).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from offbeat_render.templates import Clip, make
from offbeat_render.templates.pov_lyrics import DEFAULT_POV, hook_start
from offbeat_render.timeline import END_SLACK, downbeats

MIN_CLIPS = 10
CLIP_LEN = 19.0  # seconds every clip aims at: 18-20 s on the downbeats (timeline.plan_cuts)
HOOK_CLIPS = 2
MIN_LYRIC_LINES = 2
LYRIC_TEMPLATES = {"karaoke", "pov_lyrics"}
POVS = [DEFAULT_POV, "POV: you finally found your summer song"]


@dataclass(frozen=True)
class ClipJob:
    """One clip to render: template name, output file stem and template options."""

    name: str
    template: str
    options: dict = field(default_factory=dict)


def plan_job(job: ClipJob, analysis: dict) -> Clip:
    return make(job.template, analysis, **job.options)


# (name, template, fixed options, anchor option, anchor kinds in order of preference),
# in picking order: karaoke first, it needs lyrics the most
SLOTS = [
    (
        "07_karaoke",
        "karaoke",
        {"target_len": CLIP_LEN},
        "start",
        ["chorus_lyric", "middle_lyric", "verse_lyric", "hook"],
    ),
    ("01_pov_lyrics", "pov_lyrics", {"target_len": CLIP_LEN, "pov": POVS[0]}, "start", ["hook"]),
    ("03_drop_transition", "drop_transition", {"target_len": CLIP_LEN}, "drop", ["drop"]),
    (
        "06_drop_transition",
        "drop_transition",
        {"target_len": CLIP_LEN, "build": 10.0},
        "drop",
        ["drop"],
    ),
    (
        "08_behind_the_scenes",
        "behind_the_scenes",
        {"target_len": CLIP_LEN},
        "start",
        ["verse", "edges", "middle"],
    ),
    (
        "02_photo_dump",
        "photo_dump",
        {"target_len": CLIP_LEN},
        "start",
        ["chorus", "middle"],
    ),
    (
        "04_pov_lyrics",
        "pov_lyrics",
        {"target_len": CLIP_LEN, "pov": POVS[1]},
        "start",
        ["verse_lyric", "middle_lyric", "chorus_lyric"],
    ),
    (
        "05_photo_dump",
        "photo_dump",
        {"target_len": CLIP_LEN},
        "start",
        ["middle", "edges", "verse", "chorus"],
    ),
]
# what a karaoke slot becomes when the track has too few lyrics
NO_LYRICS = {
    "karaoke": (
        "07_base",
        "base",
        {"target_len": CLIP_LEN, "bars_per_cut": 2},
        "start",
        ["chorus", "verse", "middle"],
    )
}


def anchors(analysis: dict) -> dict[str, list[float]]:
    """Candidate start times per kind of song moment."""
    hook = analysis.get("hook") or None
    sections = sorted(analysis.get("sections") or [], key=lambda s: s["start"])
    lyrics = sorted(float(ly["start"]) for ly in analysis.get("lyrics") or [])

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
    drops = [float(t) for t in analysis.get("drops") or []]
    drops += [float(s["start"]) for s in label("drop")]
    drops += [float(s["start"]) for s in choruses + [s for s in label("chorus") if on_hook(s)]]
    return {
        "hook": [hook_start(analysis)] if hook or lyrics else [],
        "chorus": [float(s["start"]) for s in choruses] + ([float(hook["start"])] if hook else []),
        "chorus_lyric": [lyric(s) for s in choruses],
        "verse": [float(s["start"]) for s in verses],
        "verse_lyric": [lyric(s) for s in reversed(verses)],
        "middle": [float(s["start"]) for s in middle],
        "middle_lyric": [lyric(s) for s in middle],
        "edges": [float(s["start"]) for s in label("intro", "outro")],
        "drop": drops,
        "sections": [float(s["start"]) for s in sections],
        "lyrics": lyrics,
    }


def _hook_share(start: float, end: float, hook: dict | None) -> float:
    """Fraction of [start, end] inside the hook."""
    if not hook:
        return 0.0
    overlap = min(end, float(hook["end"])) - max(start, float(hook["start"]))
    return max(0.0, overlap) / max(end - start, 1e-6)


def default_jobs(analysis: dict, count: int = MIN_CLIPS) -> list[ClipJob]:
    """At least `count` clips, each starting on a different downbeat of the song."""
    marks = anchors(analysis)
    hook = analysis.get("hook") or None
    bars = downbeats(analysis)
    lyrics = sorted(analysis.get("lyrics") or [], key=lambda ly: ly["start"])
    starts: list[float] = []
    drops: list[float] = []
    shown_lines: set[int] = set()
    on_hook = 0
    few_lyrics = False  # the last karaoke pick found no window with enough lyrics

    def spread() -> list[float]:
        """Downbeats, the ones farthest from every start taken so far first."""
        if not starts:
            return bars[:: max(1, len(bars) // count)]
        return sorted(bars, key=lambda t: -min(abs(t - s) for s in starts))

    def lines_in(clip: Clip) -> set[int]:
        p = clip.plan
        return {
            i
            for i, ly in enumerate(lyrics)
            if p.start - 0.1 <= float(ly["start"]) < p.end - 0.5 and str(ly.get("text")).strip()
        }

    def full(clip: Clip) -> bool:
        """The clip reaches its length: it did not run into the end of the track."""
        return clip.plan.duration >= CLIP_LEN - END_SLACK - 1e-6

    def candidates(job: ClipJob, anchor: str | None, times: list[float]):
        """Valid (job, clip) picks in order of preference."""
        for t in [*times, *spread()] if anchor else [None]:
            if anchor == "drop" and any(abs(t - d) < 1e-6 for d in drops):
                continue  # the other drop clip already builds into this one
            cand = ClipJob(job.name, job.template, {**job.options, anchor: t}) if anchor else job
            try:
                clip = plan_job(cand, analysis)
            except ValueError:
                continue
            p = clip.plan
            hooky = _hook_share(p.start, p.end, hook) > 0.5
            if any(abs(p.start - s) < 1e-6 for s in starts) or (hooky and on_hook >= HOOK_CLIPS):
                continue
            yield cand, clip, hooky

    def take(job: ClipJob, anchor: str | None, times: list[float]) -> ClipJob | None:
        nonlocal on_hook, few_lyrics
        best = None
        few_lyrics = False
        if job.template in LYRIC_TEMPLATES:
            # a full-length window first, then the most lines no other lyric clip
            # shows, earlier anchors on ties
            scored = [
                (full(clip), len(lines_in(clip) - shown_lines), -k, cand, clip, hooky)
                for k, (cand, clip, hooky) in enumerate(
                    candidates(job, anchor, [*times, *marks["lyrics"]])
                )
            ]
            if scored:
                _, score, _, *best = max(scored, key=lambda s: s[:3])
                if job.template == "karaoke" and score < MIN_LYRIC_LINES:
                    few_lyrics = True
                    return None
        else:
            # the first pick in order of preference that reaches its length
            first = None
            for pick in candidates(job, anchor, times):
                first = first or pick
                if full(pick[1]):
                    best = pick
                    break
            best = best or first
        if best is None:
            return None
        cand, clip, hooky = best
        starts.append(clip.plan.start)
        on_hook += hooky
        if anchor == "drop":
            drops.append(cand.options["drop"])
        if cand.template in LYRIC_TEMPLATES:
            shown_lines.update(lines_in(clip))
        return cand

    picked: list[ClipJob] = []
    for name, template, options, anchor, kinds in SLOTS:
        times = [t for kind in kinds for t in marks[kind]]
        job = take(ClipJob(name, template, options), anchor, times)
        if job is None and template in NO_LYRICS and few_lyrics:
            # no window with enough lyrics: a clip that needs none
            n2, t2, o2, a2, k2 = NO_LYRICS[template]
            job = take(ClipJob(n2, t2, o2), a2, [t for kind in k2 for t in marks[kind]])
        # a track too short to give every clip its own start still gets the clip
        picked.append(job or ClipJob(name, template, options))
    jobs = sorted(picked, key=lambda j: j.name)

    k = len(jobs)
    tries = 0
    while len(jobs) < count and tries < count:
        tries += 1
        k += 1
        opts = {"target_len": CLIP_LEN, "bars_per_cut": 1 + k % 2}
        job = take(ClipJob(f"{k:02d}_base", "base", opts), "start", marks["sections"])
        if job is not None:
            jobs.append(job)
    return jobs
