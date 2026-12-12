from pathlib import Path

from offbeat_render.batch import default_jobs, plan_job
from offbeat_render.media import pick_shots
from offbeat_render.pipeline import Shot, build_command, is_image, plan_cuts
from offbeat_render.templates.behind_the_scenes import order_media

VIDEOS = [Path(f"v{i}.mp4") for i in range(10)]
PHOTOS = [Path(f"p{i}.jpg") for i in range(8)]
MEDIA = VIDEOS + PHOTOS  # upload order: all videos, then all photos

# 120 bpm, 3 minutes: downbeats every 2s
ANALYSIS = {
    "duration_sec": 180.0,
    "bpm": 120.0,
    "beats": [i * 0.5 for i in range(360)],
    "downbeats": [i * 2.0 for i in range(90)],
    "sections": [
        {"label": "intro", "start": 0.0, "end": 16.0},
        {"label": "verse", "start": 16.0, "end": 48.0},
        {"label": "chorus", "start": 48.0, "end": 80.0},
        {"label": "drop", "start": 80.0, "end": 112.0},
        {"label": "verse", "start": 112.0, "end": 144.0},
        {"label": "outro", "start": 144.0, "end": 180.0},
    ],
    "hook": {"start": 48.0, "end": 64.0, "confidence": 0.9},
    "drops": [80.0],
    "lyrics": [{"start": 48.2, "end": 51.0, "text": "line"}],
    "energy_per_sec": [],
}


def _batch_clips():
    jobs = default_jobs(ANALYSIS)
    return [(j.name, j.template, plan_job(j, ANALYSIS).segment_frames) for j in jobs]


def test_every_upload_appears_in_the_batch():
    clips = _batch_clips()
    picked = pick_shots(clips, MEDIA)
    assert sorted(picked) == sorted(name for name, _, _ in clips)
    for name, _, frames in clips:
        assert len(picked[name]) == len(frames)
    used = {s.path for shots in picked.values() for s in shots}
    assert used == set(MEDIA)


def test_clips_do_not_all_open_on_the_same_file():
    picked = pick_shots(_batch_clips(), MEDIA)
    openers = [shots[0].path for shots in picked.values()]
    assert len(set(openers)) >= len(openers) - 1


def test_photos_only_in_photo_dump_or_as_the_last_shot():
    picked = pick_shots(_batch_clips(), MEDIA)
    for name, shots in picked.items():
        kinds = [is_image(s.path) for s in shots]
        if "photo_dump" in name:
            assert all(kinds)
        else:
            assert not any(kinds[:-1])
            assert kinds[-1] == (len(shots) > 1)


def test_no_videos_means_photos_everywhere_and_no_photos_means_videos():
    clips = [("x", "pov_lyrics", [30] * 4), ("y", "photo_dump", [15] * 4)]
    assert all(is_image(s.path) for s in pick_shots(clips, PHOTOS)["x"])
    assert not any(is_image(s.path) for s in pick_shots(clips, VIDEOS)["x"])
    assert not any(is_image(s.path) for s in pick_shots(clips, VIDEOS)["y"])


def test_one_segment_clip_is_a_video():
    shots = pick_shots([("x", "base", [60])], MEDIA)["x"]
    assert not is_image(shots[0].path)


def test_same_input_gives_same_picks():
    clips = _batch_clips()
    durations = {v: 30.0 for v in VIDEOS}
    assert pick_shots(clips, MEDIA, durations) == pick_shots(clips, MEDIA, durations)


def test_photo_dump_prefers_photos_and_falls_back_to_videos():
    clips = [("x", "photo_dump", [15] * 6)]
    assert all(is_image(s.path) for s in pick_shots(clips, MEDIA)["x"])
    assert len(pick_shots(clips, VIDEOS)["x"]) == 6


def test_behind_the_scenes_videos_then_a_photo_survives_order_media():
    shots = pick_shots([("x", "behind_the_scenes", [60] * 5)], MEDIA)["x"]
    assert [is_image(s.path) for s in shots] == [False, False, False, False, True]
    assert order_media(shots) == shots


def test_no_repeat_inside_a_clip_while_files_remain():
    shots = pick_shots([("x", "base", [30] * 6)], MEDIA)["x"]
    assert len({s.path for s in shots}) == 6
    shots = pick_shots([("x", "base", [30] * 5)], [Path("a.jpg"), Path("b.jpg")])["x"]
    assert all(a.path != b.path for a, b in zip(shots, shots[1:], strict=False))


def test_video_offsets_leave_room_for_the_segment():
    durations = {v: 10.0 for v in VIDEOS}
    durations[VIDEOS[0]] = 1.0  # shorter than the segment: start at 0, ffmpeg loops it
    picked = pick_shots(_batch_clips(), VIDEOS, durations)
    offsets = []
    for name, _, frames in _batch_clips():
        for shot, n in zip(picked[name], frames, strict=True):
            assert 0.0 <= shot.offset <= max(0.0, durations[shot.path] - n / 30)
            offsets.append(shot.offset)
    assert len(set(offsets)) > 5  # not every video starts at 0


def test_unknown_length_and_photos_start_at_zero():
    picked = pick_shots([("x", "base", [30] * 4)], [Path("a.mp4"), Path("b.jpg")])
    assert all(s.offset == 0.0 for s in picked["x"])


def test_build_command_seeks_video_shots_and_still_takes_paths(tmp_path):
    plan = plan_cuts([0.0, 2.0, 4.0, 6.0, 8.0], start=0.0, target_len=8.0)
    media = [Shot(Path("a.mp4"), 3.25), Path("b.mp4"), Shot(Path("c.jpg"), 9.0)]
    cmd = build_command(plan, Path("t.wav"), media, tmp_path / "o.mp4")
    i = cmd.index("a.mp4")
    assert cmd[i - 5 : i - 3] == ["-ss", "3.250"]
    j = cmd.index("b.mp4")
    assert cmd[j - 5] != "-ss"
    assert "9.000" not in cmd  # photos ignore the offset
