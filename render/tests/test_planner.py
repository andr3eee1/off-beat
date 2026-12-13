from conftest import ANALYSIS
from offbeat_render.planner import HOOK_CLIPS, MIN_CLIPS, default_jobs, plan_job
from offbeat_render.timeline import MAX_LEN, MIN_LEN

# the 64 s track from issue #67: 80 bpm, six sections, no drops, hook on the second chorus
SONG = {
    "duration_sec": 64.0,
    "bpm": 80.0,
    "beats": [round(1.022 + i * 0.75, 3) for i in range(81)],
    "downbeats": [round(1.022 + i * 3.0, 3) for i in range(21)],
    "sections": [
        {"label": "verse", "start": 0.0, "end": 16.0},
        {"label": "pre_chorus", "start": 16.0, "end": 25.0},
        {"label": "chorus", "start": 25.0, "end": 34.0},
        {"label": "verse", "start": 34.0, "end": 46.0},
        {"label": "chorus", "start": 46.0, "end": 61.0},
        {"label": "outro", "start": 61.0, "end": 64.0},
    ],
    "hook": {"start": 49.022, "end": 61.022, "confidence": 0.9},
    "drops": [],
    "lyrics": [
        {"start": t, "end": t + 2.0, "text": "line"}
        for t in (2.0, 9.0, 17.0, 26.0, 30.0, 35.0, 40.0, 49.5, 55.0)
    ],
    "energy_per_sec": [],
}
TEMPLATES = {"pov_lyrics", "photo_dump", "drop_transition", "karaoke", "behind_the_scenes"}


def _hook_share(p, hook) -> float:
    return max(0.0, min(p.end, hook["end"]) - max(p.start, hook["start"])) / (p.end - p.start)


def test_ten_distinct_clips_with_every_template():
    jobs = default_jobs(ANALYSIS)
    assert len(jobs) >= MIN_CLIPS
    assert len({j.name for j in jobs}) == len(jobs)
    assert {j.template for j in jobs} >= TEMPLATES | {"base"}


def test_clips_spread_over_the_song():
    plans = {j.name: plan_job(j, SONG).plan for j in default_jobs(SONG)}
    starts = [p.start for p in plans.values()]
    assert len(plans) >= MIN_CLIPS
    assert len(set(starts)) == len(starts), "two clips start on the same downbeat"
    assert 1 <= sum(_hook_share(p, SONG["hook"]) > 0.5 for p in plans.values()) <= HOOK_CLIPS
    bars = set(SONG["downbeats"])
    for name, p in plans.items():
        assert p.start in bars and p.end in bars, name
        assert MIN_LEN <= p.duration <= MAX_LEN, name
    for s in SONG["sections"][:-1]:
        assert any(s["start"] - 3.0 < t < s["end"] for t in starts), s["label"]


def test_two_drop_clips_build_into_different_drops():
    analysis = {**SONG, "drops": [25.022, 46.022]}
    drops = [j.options["drop"] for j in default_jobs(analysis) if j.template == "drop_transition"]
    assert len(drops) == 2 and drops[0] != drops[1]


def test_a_short_track_still_gets_every_template():
    short = {**SONG, "downbeats": [round(1.022 + i * 3.0, 3) for i in range(7)]}
    short["sections"] = SONG["sections"][:2]
    jobs = default_jobs(short)
    assert {j.template for j in jobs} >= TEMPLATES
    for j in jobs:
        plan_job(j, short)


# a live take like in #97: lyrics only at the start and the end, the hook in between
LIVE = {
    **{k: SONG[k] for k in ("bpm", "energy_per_sec")},
    "duration_sec": 166.0,
    "beats": [i * 0.5 for i in range(332)],
    "downbeats": [i * 2.0 for i in range(83)],
    "sections": [
        {"label": "verse", "start": 0.0, "end": 24.0},
        {"label": "chorus", "start": 24.0, "end": 44.0},
        {"label": "verse", "start": 44.0, "end": 100.0},
        {"label": "chorus", "start": 100.0, "end": 140.0},
        {"label": "outro", "start": 140.0, "end": 166.0},
    ],
    "hook": {"start": 24.6, "end": 43.3, "confidence": 0.6},
    "drops": [],
    "lyrics": [
        {"start": t, "end": t + 2.0, "text": "sung"}
        for t in (1.4, 4.0, 7.0, 10.0, 13.0, 16.0, 19.0, 22.0, 142.0, 144.0, 146.0, 148.0, 150.0)
    ],
}


def _lines(p, analysis) -> int:
    return sum(p.start <= ly["start"] < p.end for ly in analysis["lyrics"])


def test_lyric_clips_go_where_the_lyrics_are():
    jobs = {j.name: j for j in default_jobs(LIVE)}
    for name in ("07_karaoke", "01_pov_lyrics", "04_pov_lyrics"):
        assert _lines(plan_job(jobs[name], LIVE).plan, LIVE) >= 2, name


def test_karaoke_without_lyrics_becomes_a_base_clip_not_a_third_photo_dump():
    for lyrics in (LIVE["lyrics"][:1], []):
        analysis = {**LIVE, "lyrics": lyrics}
        jobs = {j.name: j for j in default_jobs(analysis)}
        assert "07_karaoke" not in jobs
        assert jobs["07_base"].template == "base"
        assert len(jobs) >= MIN_CLIPS
        templates = [j.template for j in jobs.values()]
        assert templates.count("photo_dump") == 2
        assert {"pov_lyrics", "drop_transition", "behind_the_scenes", "base"} <= set(templates)
        starts = [plan_job(j, analysis).plan.start for j in jobs.values()]
        assert len(set(starts)) == len(starts)


def test_every_default_clip_is_18_to_20_seconds_on_a_long_track():
    for analysis in (LIVE, {**LIVE, "lyrics": []}):
        jobs = default_jobs(analysis)
        plans = [plan_job(j, analysis).plan for j in jobs]
        assert len(jobs) >= MIN_CLIPS
        assert all(18.0 - 1e-6 <= p.duration <= 20.0 + 1e-6 for p in plans), [
            (j.name, p.duration) for j, p in zip(jobs, plans, strict=True)
        ]
        assert len({p.start for p in plans}) == len(plans)
