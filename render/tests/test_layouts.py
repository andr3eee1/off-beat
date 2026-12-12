import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest
from offbeat_render import people
from offbeat_render.media import (
    LAYOUTS,
    Placement,
    frame_shot,
    pick_shots,
    reframe,
    same_picture,
)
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
V = Path("live.mp4")
LEAD_BAND = [(0.5, 0.25), (0.2, 0.12), (0.8, 0.1)]  # (x, size) of the lead, bass, drums


def _seen(*faces: Face, times=(9.0, 10.0, 11.0)) -> list[Face]:
    """Each face in every sample at `times`, at the same spot."""
    return [Face(t, f.x, f.y, f.size) for t in times for f in faces]


BAND = People(aspect=16 / 9, faces=_seen(BASS, LEAD, DRUMS))


def test_people_at_largest_first_where_they_are_mid_window():
    assert BAND.at(9.5, 10.5) == [LEAD, BASS, DRUMS]
    assert BAND.at(40.0, 42.0) == []  # nobody sampled near


def test_people_at_counts_two_faces_in_one_spot_once():
    near = Face(10.0, 0.52, 0.5, 0.1)
    twice = People(aspect=16 / 9, faces=_seen(LEAD, near))
    assert twice.at(9.5, 10.5) == [LEAD]


def test_a_camera_cut_inside_the_window_means_nobody_is_clear():
    cut = People(aspect=16 / 9, faces=BAND.faces, cuts=[10.2])
    assert cut.at(9.5, 10.5) == []
    # the samples of the other scene do not count either: only 9.0 and 10.0 are left
    assert cut.at(9.2, 10.1) == [LEAD, BASS, DRUMS]
    # a scene too short for two samples is never clear
    assert People(aspect=16 / 9, faces=BAND.faces, cuts=[9.5, 10.5]).at(9.6, 10.4) == []


def test_a_face_in_one_sample_only_is_a_flicker():
    flicker = People(aspect=16 / 9, faces=[*_seen(LEAD), Face(10.0, 0.2, 0.6, 0.12)])
    assert flicker.at(9.5, 10.5) == [LEAD]
    gone = People(aspect=16 / 9, faces=_seen(LEAD, times=(9.0, 10.0)))
    assert gone.at(10.2, 11.2) == []  # not seen after the middle: maybe a missed cut


def test_scenes_split_the_video_at_its_cuts():
    p = People(aspect=1.0, faces=[], cuts=[4.0, 9.5])
    assert p.scenes(20.0) == [(0.0, 4.0), (4.0, 9.5), (9.5, 20.0)]
    assert p.scene(5.0) == (4.0, 9.5)
    assert p.steady(4.5, 9.0) and not p.steady(3.0, 5.0)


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


def test_a_continuous_shot_is_reframed_on_every_cut():
    # one synced wide video, sung throughout, no camera cut: lead, close-up, lead, ...
    faces = [Face(float(t), 0.5, 0.3, 0.25) for t in range(30)]
    place = Placement(sync={V: 0.0}, people={V: People(16 / 9, faces)}, vocals=[(0.0, 30.0)])
    shots = pick_shots(
        [("01_pov_lyrics", "pov_lyrics", [60] * 6, 2.0)], [V], {V: 30.0}, placement=place
    )
    shots = shots["01_pov_lyrics"]
    assert [s.offset for s in shots] == [2.0, 4.0, 6.0, 8.0, 10.0, 12.0]  # still in sync
    for a, b in zip(shots, shots[1:], strict=False):
        assert not same_picture(a, b)
    assert {s.focus[0].x for s in shots} == {0.5}  # always the lead while they sing


def test_a_narrow_video_gets_a_close_up_instead():
    narrow = People(9 / 16, _seen(Face(10.0, 0.5, 0.35, 0.15)))
    shot = reframe(Shot(V, 9.5), narrow, 1.0)
    assert shot.layout == FILL and shot.focus[0].zoom > 1.3
    nobody = People(9 / 16, [])
    assert reframe(Shot(V, 9.5), nobody, 1.0) == Shot(V, 9.5)


def test_long_videos_give_each_segment_another_scene():
    long = People(16 / 9, [], cuts=[5.0, 10.0, 15.0, 20.0, 25.0])
    place = Placement(people={V: long})
    shots = pick_shots([("09_base", "base", [60] * 8)], [V], {V: 30.0}, placement=place)["09_base"]
    scenes = [long.scene(s.offset) for s in shots]
    for s, scene in zip(shots, scenes, strict=True):
        assert scene[0] <= s.offset and s.offset + 2.0 <= scene[1]  # never across a cut
    assert all(a != b for a, b in zip(scenes, scenes[1:], strict=False))
    assert len(set(scenes)) == 6  # every scene before any one comes back


def test_nobody_clear_for_long_alternates_full_frame_and_middle_crop():
    place = Placement(people={V: People(16 / 9, [])}, vocals=[(0.0, 30.0)], sync={V: 0.0})
    clips = [("01_pov_lyrics", "pov_lyrics", [60] * 4, 2.0)]
    shots = pick_shots(clips, [V], {V: 30.0}, placement=place)["01_pov_lyrics"]
    assert [s.layout for s in shots] == [FIT, FILL, FIT, FILL]


def test_nobody_in_the_shot_shows_the_whole_frame():
    empty = People(aspect=16 / 9, faces=[])
    assert frame_shot(V, 0.0, 1.0, empty, "person", True, None, random.Random(0)).layout == FIT


def test_split_needs_two_people_and_a_wide_frame():
    solo = People(aspect=16 / 9, faces=_seen(LEAD))
    assert frame_shot(V, 9.5, 1.0, solo, SPLIT, False, None, random.Random(0)).layout == FILL
    narrow = People(aspect=4 / 3, faces=_seen(LEAD, BASS))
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
def test_scan_reads_narrow_and_wide_videos(tmp_path):
    narrow = tmp_path / "narrow.mp4"
    wide = tmp_path / "wide.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=360x640:r=25:d=3", "-pix_fmt", "yuv420p", str(narrow))
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=3", "-pix_fmt", "yuv420p", str(wide))
    tall = people.scan(narrow)
    assert tall is not None and not tall.wide
    found = people.scan(wide)
    assert found is not None
    assert abs(found.aspect - 16 / 9) < 0.01
    assert found.faces == []  # a test pattern has no faces


def test_scan_can_be_turned_off(monkeypatch, tmp_path):
    monkeypatch.setenv("OFFBEAT_PEOPLE", "0")
    assert people.scan(tmp_path / "any.mp4") is None


@needs_ffmpeg
def test_framed_videos_are_swapped_for_the_wide_original(tmp_path):
    from offbeat_render.batch import original

    job = tmp_path / "job_1"
    for d in ("input", "framed", "attempt_2/framed"):
        (job / d).mkdir(parents=True)
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=1", str(job / "input/media_01.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=360x640:r=25:d=1", str(job / "input/media_02.mp4"))
    for d in ("framed", "attempt_2/framed"):
        for name in ("media_01.mp4", "media_02.mp4", "media_03.mp4", "media_04.jpg"):
            (job / d / name).write_bytes(b"")
    framed = job / "framed"
    assert original(framed / "media_01.mp4") == job / "input/media_01.mp4"
    assert original(job / "attempt_2/framed/media_01.mp4") == job / "input/media_01.mp4"
    assert original(framed / "media_02.mp4") == framed / "media_02.mp4"  # not wide
    assert original(framed / "media_03.mp4") == framed / "media_03.mp4"  # no original
    assert original(framed / "media_04.jpg") == framed / "media_04.jpg"  # photos stay framed
    assert original(job / "input/media_01.mp4") == job / "input/media_01.mp4"


def test_out_of_time_footage_comes_only_from_the_chorus_or_drop():
    from offbeat_render.batch import hot_parts
    from offbeat_render.media import overlap

    analysis = {
        "sections": [
            {"label": "verse", "start": 0.0, "end": 20.0},
            {"label": "chorus", "start": 20.0, "end": 30.0},
            {"label": "drop", "start": 40.0, "end": 50.0},
        ],
        "hook": {"start": 22.0, "end": 28.0},
    }
    assert hot_parts(analysis) == [(20.0, 30.0), (22.0, 28.0), (40.0, 50.0)]
    assert overlap([(0.0, 25.0), (25.0, 60.0)], [(20.0, 30.0)]) == [(20.0, 25.0), (25.0, 30.0)]

    # the video starts 5 s into the song: its chorus and drop are at 15-25 and 35-45
    long = People(16 / 9, [], cuts=[18.0, 40.0])
    place = Placement(sync={V: 5.0}, people={V: long}, hot=hot_parts(analysis))
    assert place.hot_parts(V, 60.0) == [(15.0, 25.0), (17.0, 23.0), (35.0, 45.0)]
    shots = pick_shots([("09_base", "base", [60] * 6)], [V], {V: 60.0}, placement=place)
    for s in shots["09_base"]:
        assert 15.0 <= s.offset <= 23.0 or 35.0 <= s.offset <= 43.0
        assert long.steady(s.offset, s.offset + 2.0)  # and never across a camera cut


def test_videos_not_placed_in_the_song_use_any_part():
    place = Placement(hot=[(20.0, 30.0)])
    shots = pick_shots([("09_base", "base", [60] * 8)], [V], {V: 60.0}, placement=place)
    assert any(not 20.0 <= s.offset <= 28.0 for s in shots["09_base"])
