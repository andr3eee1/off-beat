import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest
from offbeat_render import people
from offbeat_render.media import LAYOUTS, Placement, frame_shot, pick_shots
from offbeat_render.people import Face, People
from offbeat_render.pipeline import (
    FILL,
    FIT,
    HEIGHT,
    PUNCH,
    SPLIT,
    WIDTH,
    Focus,
    Shot,
    build_command,
    default_punches,
    plan_cuts,
    punch_filter,
    render_clip,
)

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

LEAD = Face(t=10.0, x=0.5, y=0.3, size=0.25)
BASS = Face(t=10.0, x=0.2, y=0.6, size=0.12)
DRUMS = Face(t=10.0, x=0.85, y=0.5, size=0.1)
BAND = People(aspect=16 / 9, faces=[BASS, LEAD, DRUMS, Face(t=20.0, x=0.5, y=0.3, size=0.2)])
V = Path("live.mp4")
LEAD_BAND = [(0.5, 0.25), (0.2, 0.12), (0.8, 0.1)]  # (x, size) of the lead, bass, drums


def test_people_at_takes_the_nearest_sample_largest_first():
    assert BAND.at(10.4) == [LEAD, BASS, DRUMS]
    assert BAND.at(19.0) == [BAND.faces[3]]
    assert BAND.at(40.0) == []  # no sample near enough


def test_people_at_counts_two_faces_in_one_spot_once():
    twice = People(aspect=16 / 9, faces=[LEAD, Face(t=10.0, x=0.52, y=0.5, size=0.1)])
    assert twice.at(10.0) == [LEAD]


def _shot(want: str, sung: bool = False, last: Focus | None = None) -> Shot:
    return frame_shot(V, 9.5, 1.0, BAND, want, sung, last, random.Random(0))


def test_sung_segments_crop_on_the_lead():
    shot = _shot(SPLIT, sung=True)
    assert shot.layout == FILL
    assert shot.focus == (Focus(LEAD.x, LEAD.y, LEAD.size),)


def test_split_shows_the_band_lead_first():
    shot = _shot(SPLIT)
    assert shot.layout == SPLIT
    assert [f.x for f in shot.focus] == [LEAD.x, BASS.x, DRUMS.x]


def test_person_crop_shows_someone_else_than_the_last_shot():
    for last in (Focus(BASS.x, BASS.y, BASS.size), Focus(DRUMS.x, DRUMS.y, DRUMS.size)):
        shot = _shot("person", last=last)
        assert shot.layout == FILL
        assert abs(shot.focus[0].x - last.x) > 0.12
        # the band before the lead
        assert shot.focus[0].x != LEAD.x


def test_nobody_in_the_shot_shows_the_whole_frame():
    empty = People(aspect=16 / 9, faces=[])
    assert frame_shot(V, 0.0, 1.0, empty, "person", True, None, random.Random(0)).layout == FIT


def test_split_needs_two_people_and_a_wide_frame():
    solo = People(aspect=16 / 9, faces=[LEAD])
    assert frame_shot(V, 9.5, 1.0, solo, SPLIT, False, None, random.Random(0)).layout == FILL
    narrow = People(aspect=4 / 3, faces=[LEAD, BASS])
    assert frame_shot(V, 9.5, 1.0, narrow, SPLIT, False, None, random.Random(0)).layout == FILL


def test_pick_shots_cycles_the_template_layouts_between_vocals():
    faces = [Face(t=float(t), x=x, y=0.4, size=s) for t in range(60) for x, s in LEAD_BAND]
    place = Placement(people={V: People(aspect=16 / 9, faces=faces)}, vocals=[(2.0, 4.0)])
    clips = [("09_base", "base", [60] * 6, 0.0)]
    shots = pick_shots(clips, [V], {V: 60.0}, placement=place)["09_base"]
    layouts = [s.layout for s in shots]
    # segment 1 (2-4 s) is sung: the lead; the others follow LAYOUTS["base"]
    assert shots[1].layout == FILL and shots[1].focus[0].x == 0.5
    free = [layouts[0], *layouts[2:]]
    want = [{"person": FILL}.get(w, w) for w in LAYOUTS["base"]]
    assert free == (want * 2)[:5]


def test_videos_without_people_keep_the_centre_crop():
    clips = [("09_base", "base", [60] * 3, 0.0)]
    shots = pick_shots(clips, [V], {V: 60.0}, placement=Placement())["09_base"]
    assert all(s.layout == FILL and not s.focus for s in shots)


def test_build_command_layout_filters():
    plan = plan_cuts([0.0, 2.0, 4.0, 6.0, 8.0], min_len=1.0, target_len=8.0)
    f = Focus(0.3, 0.4, 0.1)
    media = [Shot(V, 0, FILL, (f,)), Shot(V, 2, FIT), Shot(V, 4, SPLIT, (f,)), Shot(V, 6)]
    cmd = build_command(plan, Path("a.wav"), media, Path("o.mp4"))
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "clip(0.3000*iw-ow/2,0,iw-ow)" in graph  # crop on the person
    assert "boxblur" in graph and "overlay=0:(H-h)/2" in graph  # fit on blur
    assert "vstack=inputs=3" in graph  # split
    assert "zoompan" in graph  # punch on the cuts


def test_punches_land_on_the_inner_cuts_only():
    plan = plan_cuts([0.0, 2.0, 4.0, 6.0], min_len=1.0, target_len=6.0)
    assert default_punches(plan) == {60: PUNCH, 120: PUNCH}
    z = punch_filter(default_punches(plan))
    assert "between(in,60,65)" in z and "between(in,120,125)" in z
    assert punch_filter({}) is None
    cmd = build_command(plan, Path("a.wav"), [V], Path("o.mp4"), punches={})
    assert "zoompan" not in cmd[cmd.index("-filter_complex") + 1]


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@needs_ffmpeg
def test_every_layout_renders_full_size_and_on_time(tmp_path):
    audio = tmp_path / "a.wav"
    wide = tmp_path / "wide.mp4"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=10", str(audio))
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=10", "-pix_fmt", "yuv420p", str(wide))
    plan = plan_cuts([0.0, 1.0, 2.0, 3.0, 4.0], min_len=1.0, target_len=4.0)
    f = (Focus(0.2, 0.5, 0.05), Focus(0.8, 0.5, 0.3))
    media = [Shot(wide, 0, FILL, f[:1]), Shot(wide, 1, FIT), Shot(wide, 2, SPLIT, f), Shot(wide)]
    out = tmp_path / "o.mp4"
    render_clip(plan, audio, media, out)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v", "-count_frames"]
        + ["-show_entries", "stream=width,height,nb_read_frames", "-of", "json", str(out)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    video = json.loads(probe)["streams"][0]
    assert (video["width"], video["height"]) == (WIDTH, HEIGHT)
    assert int(video["nb_read_frames"]) == plan.total_frames


@needs_ffmpeg
def test_scan_skips_narrow_videos_and_reads_wide_ones(tmp_path):
    narrow = tmp_path / "narrow.mp4"
    wide = tmp_path / "wide.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=360x640:r=25:d=3", "-pix_fmt", "yuv420p", str(narrow))
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=3", "-pix_fmt", "yuv420p", str(wide))
    assert people.scan(narrow) is None
    found = people.scan(wide)
    assert found is not None
    assert abs(found.aspect - 16 / 9) < 0.01
    assert found.faces == []  # a test pattern has no faces


def test_scan_can_be_turned_off(monkeypatch, tmp_path):
    monkeypatch.setenv("OFFBEAT_PEOPLE", "0")
    assert people.scan(tmp_path / "any.mp4") is None
