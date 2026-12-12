import json
import shutil
import subprocess
from pathlib import Path

import pytest
from offbeat_render import batch
from offbeat_render.__main__ import main
from offbeat_render.batch import HOOK_CLIPS, ClipJob, default_jobs, plan_job, render_batch
from offbeat_render.pipeline import MAX_LEN, MIN_LEN, ClipPlan, build_command, plan_cuts
from offbeat_render.templates import pov_lyrics

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

# 120 bpm over 60s: beats every 0.5s, downbeats every 2s
ANALYSIS = {
    "duration_sec": 60.0,
    "bpm": 120.0,
    "beats": [i * 0.5 for i in range(120)],
    "downbeats": [i * 2.0 for i in range(30)],
    "sections": [
        {"label": "intro", "start": 0.0, "end": 8.0},
        {"label": "chorus", "start": 16.0, "end": 32.0},
        {"label": "drop", "start": 32.0, "end": 48.0},
    ],
    "hook": {"start": 16.0, "end": 32.0, "confidence": 0.9},
    "drops": [32.0],
    "lyrics": [{"start": 16.2, "end": 19.0, "text": "first line"}],
    "energy_per_sec": [],
}


def test_default_jobs_gives_ten_distinct_clips():
    jobs = default_jobs(ANALYSIS)
    assert len(jobs) >= 10
    assert len({j.name for j in jobs}) == len(jobs)
    assert {j.template for j in jobs} >= {
        "pov_lyrics",
        "photo_dump",
        "drop_transition",
        "karaoke",
        "behind_the_scenes",
        "base",
    }
    base = [plan_cuts(ANALYSIS["downbeats"], **j.options) for j in jobs if j.template == "base"]
    assert len({p.start for p in base}) == len(base)
    assert all(MIN_LEN <= p.duration <= MAX_LEN for p in base)


# the 64s track from issue #67: 80 bpm, six sections, no drops, hook on the second chorus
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


def _hook_share(plan: ClipPlan, hook: dict) -> float:
    overlap = min(plan.end, hook["end"]) - max(plan.start, hook["start"])
    return max(0.0, overlap) / (plan.end - plan.start)


def test_default_jobs_spread_over_the_song():
    jobs = default_jobs(SONG)
    plans = {j.name: plan_job(j, SONG) for j in jobs}
    starts = [p.start for p in plans.values()]
    assert len(jobs) >= 10
    assert len(set(starts)) == len(starts), "two clips start on the same downbeat"
    on_hook = [n for n, p in plans.items() if _hook_share(p, SONG["hook"]) > 0.5]
    assert 1 <= len(on_hook) <= HOOK_CLIPS
    bars = set(SONG["downbeats"])
    for name, p in plans.items():
        assert p.start in bars and p.end in bars, name
        assert MIN_LEN <= p.duration <= MAX_LEN, name
    # every section except the 3s outro has a clip starting in it
    for s in SONG["sections"][:-1]:
        assert any(s["start"] - 3.0 < t < s["end"] for t in starts), s["label"]


def test_default_jobs_two_drop_clips_build_into_different_drops():
    analysis = {**SONG, "drops": [25.022, 46.022]}
    drops = [j.options["drop"] for j in default_jobs(analysis) if j.template == "drop_transition"]
    assert len(drops) == 2 and drops[0] != drops[1]


def test_default_jobs_short_track_still_gives_every_template():
    short = {**SONG, "downbeats": [round(1.022 + i * 3.0, 3) for i in range(7)]}
    short["sections"] = SONG["sections"][:2]
    jobs = default_jobs(short)
    assert {j.template for j in jobs} >= {
        "pov_lyrics",
        "photo_dump",
        "drop_transition",
        "karaoke",
        "behind_the_scenes",
    }
    for j in jobs:
        plan_job(j, short)


def test_template_start_overrides_the_hook():
    clip = pov_lyrics.plan(SONG, target_len=12.0, start=35.0)
    assert clip.start == 34.022


def test_build_command_caps_threads():
    plan = ClipPlan(cuts=[0.0, 2.0, 4.0, 8.0])
    media = [Path("a.jpg")]
    cmd = build_command(plan, Path("t.wav"), media, Path("o.mp4"), threads=2)
    assert cmd[cmd.index("-threads") + 1] == "2"
    assert cmd[cmd.index("-filter_complex_threads") + 1] == "2"
    assert cmd.index("-threads") < cmd.index("o.mp4")
    plain = build_command(plan, Path("t.wav"), media, Path("o.mp4"))
    assert "-threads" not in plain and "-filter_complex_threads" not in plain


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    d = tmp_path_factory.mktemp("batch_assets")
    audio = d / "track.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=60", str(audio))
    photos = []
    for name in ["red", "green"]:
        p = d / f"{name}.png"
        _ffmpeg("-f", "lavfi", "-i", f"color=c={name}:s=1600x900", "-frames:v", "1", str(p))
        photos.append(p)
    return audio, photos


def _size(path: Path) -> str:
    return subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries"]
        + ["stream=width,height", "-of", "csv=p=0:s=x", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


SMALL_JOBS = [
    ClipJob("a_base", "base", {"start": 0.0, "target_len": 8.0}),
    ClipJob("b_photo_dump", "photo_dump", {"target_len": 8.0}),
    ClipJob("c_drop", "drop_transition", {"target_len": 8.0}),
    ClipJob("d_bad", "nope"),
]


@needs_ffmpeg
def test_render_batch_renders_in_parallel_and_reports_failures(assets, tmp_path):
    audio, photos = assets
    result = render_batch(ANALYSIS, audio, photos, tmp_path / "clips", jobs=SMALL_JOBS, workers=2)
    assert result["workers"] == 2
    assert result["rendered"] == 3 and result["failed"] == 1
    by_name = {c["name"]: c for c in result["clips"]}
    assert "unknown template" in by_name["d_bad"]["error"]
    for name in ["a_base", "b_photo_dump", "c_drop"]:
        out = Path(by_name[name]["path"])
        assert out == tmp_path / "clips" / f"{name}.mp4"
        assert _size(out) == "1080x1920"
    assert by_name["c_drop"]["template"] == "drop_transition"


@needs_ffmpeg
def test_prescale_photo_is_exact_frame_size(assets, tmp_path):
    _, photos = assets
    out = batch.prescale_photo(photos[0], tmp_path / "p.jpg")
    assert _size(out) == "1080x1920"


@needs_ffmpeg
def test_cli_batch(assets, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(batch, "default_jobs", lambda analysis: SMALL_JOBS[:2])
    audio, photos = assets
    analysis = tmp_path / "analysis.json"
    analysis.write_text(json.dumps(ANALYSIS))
    out = tmp_path / "clips"
    assert main([str(analysis), str(audio), *map(str, photos), "-o", str(out), "--batch"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["rendered"] == 2
    assert sorted(p.name for p in out.glob("*.mp4")) == ["a_base.mp4", "b_photo_dump.mp4"]
