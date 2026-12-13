from pathlib import Path

from offbeat_render.ffmpeg import FILL, FIT, SPLIT, Shot
from offbeat_render.footage import Take, View
from offbeat_render.shots import ClipRequest, Song, on_member, pick_shots, stills

MV, OTHER, ARTIST = Path("mv.mp4"), Path("crowd.mp4"), Path("artist.mp4")
SEG = [60] * 4  # four 2 s segments
PHOTO = Path("p.jpg")


def take(path: Path, **kw) -> Take:
    return Take(path, length=kw.pop("length", 30.0), **kw)


def clip(template: str = "base", start: float | None = 50.0, seg=SEG) -> list[ClipRequest]:
    return [ClipRequest("c", template, seg, start)]


def test_a_synced_video_plays_its_own_moment():
    takes = [take(MV, sync=40.0), take(ARTIST)]
    shots = pick_shots(clip(), [], takes, Song(vocals=[(50.0, 58.0)]))["c"]
    assert [s.take for s in shots] == [MV] * 4
    assert [s.offset for s in shots] == [10.0, 12.0, 14.0, 16.0]


def test_the_artist_out_of_sync_stays_out_of_sung_segments():
    takes = [take(ARTIST), take(OTHER, other=True)]
    shots = pick_shots(clip(), [], takes, Song(vocals=[(50.0, 54.0)]))["c"]
    assert [s.take for s in shots[:2]] == [OTHER, OTHER]
    assert ARTIST in [s.take for s in shots[2:]]


def test_without_lyrics_the_artist_goes_anywhere():
    takes = [take(ARTIST), take(OTHER, other=True)]
    shots = pick_shots(clip(), [], takes, Song())["c"]
    assert {s.take for s in shots} == {ARTIST, OTHER}


def test_photo_dump_shows_photos_others_end_on_one():
    takes = [take(ARTIST)]
    reqs = [ClipRequest("a", "photo_dump", SEG, 0.0), ClipRequest("b", "karaoke", SEG, 0.0)]
    got = pick_shots(reqs, [PHOTO], takes, Song())
    assert {s.path for s in got["a"]} == {PHOTO}
    assert [s.path == PHOTO for s in got["b"]] == [False, False, False, True]


def test_a_synced_video_off_its_moment_lends_only_its_hot_parts():
    # the video holds the song from 100 s on, the clip plays 0-12 s: never in sync
    takes = [take(MV, sync=100.0, length=60.0), take(ARTIST, other=True)]
    song = Song(hot=[(120.0, 130.0)])  # 20-30 s into the video
    shots = pick_shots(clip(start=0.0, seg=[60] * 6), [], takes, song)["c"]
    lent = [s.offset for s in shots if s.take == MV]
    assert lent and all(20.0 <= t <= 28.0 for t in lent)


def test_long_takes_lend_footage_scene_by_scene():
    long = take(ARTIST, length=60.0, cuts=[20.0, 40.0])
    shots = pick_shots(clip(start=None, seg=[60] * 6), [], [long], Song())["c"]
    for s in shots:
        a, b = long.scene(s.offset)
        assert s.offset + 2.0 <= b + 1e-6


BAND = Take(
    ARTIST,
    length=60.0,
    aspect=16 / 9,
    views=[
        View("singer", Path("singer.mp4")),
        View("bass", Path("bass.mp4")),
        View("drums", Path("drums.mp4"), seen=((0.0, 5.0),)),
    ],
)


def test_the_lead_view_while_someone_sings():
    shots = pick_shots(clip(), [], [BAND], Song(vocals=[(0.0, 100.0)]))["c"]
    assert {s.path for s in shots if s.layout == FILL and s.zoom == 1.0} <= {Path("singer.mp4")}
    assert all(s.take == ARTIST for s in shots)


def test_member_shots_in_runs_then_one_of_the_whole_band():
    shots = pick_shots(clip("pov_lyrics", start=None, seg=[60] * 8), [], [BAND], Song())["c"]
    close = [s.face and s.layout == FILL for s in shots]
    assert close[:2] == [True] * 2 and not close[2]
    assert close[:6] == [True, True, False] * 2  # two people shots, then the whole band


def test_between_vocals_the_template_cycles_members_full_frame_and_split():
    shots = pick_shots(clip("base", start=None, seg=[60] * 8), [], [BAND], Song())["c"]
    layouts = {s.layout for s in shots}
    assert layouts == {FILL, FIT, SPLIT}
    split = next(s for s in shots if s.layout == SPLIT)
    assert Path("drums.mp4") not in split.split or split.offset + 2.0 <= 5.25
    members = {s.path for s in shots if s.layout == FILL}
    assert members & {Path("bass.mp4"), Path("drums.mp4")}


def test_every_cut_shows_a_new_picture():
    shots = pick_shots(clip("pov_lyrics", start=None, seg=[60] * 8), [], [BAND], Song())["c"]
    for a, b in zip(shots, shots[1:], strict=False):
        assert (a.layout, a.files, a.zoom) != (b.layout, b.files, b.zoom)


def test_a_take_without_views_is_shown_whole():
    wide = take(ARTIST, aspect=16 / 9)
    shots = pick_shots(clip("base", start=None), [], [wide], Song())["c"]
    assert {s.path for s in shots} == {ARTIST}
    assert {s.layout for s in shots} <= {FILL, FIT}


def _photo_dump_and_karaoke(photos, takes):
    reqs = [ClipRequest("a", "photo_dump", SEG, 0.0), ClipRequest("b", "karaoke", SEG, 0.0)]
    picked = pick_shots(reqs, photos, takes, Song())
    grabs: list[Shot] = []

    def grab(s: Shot) -> Path:
        grabs.append(s)
        return Path(f"still{len(grabs)}.jpg")

    return picked, stills(picked, {"a": "photo_dump", "b": "karaoke"}, grab), grabs


def test_photo_dump_of_only_videos_is_made_of_stills_of_the_picked_shots():
    picked, got, grabs = _photo_dump_and_karaoke([], [take(ARTIST), take(OTHER)])
    assert all(s.path.suffix == ".jpg" and s.offset == 0.0 for s in got["a"])
    # each still is the frame of the shot that would have played, grabbed once
    assert grabs == list(dict.fromkeys(picked["a"]))
    assert len({s.offset for s in picked["a"]}) > 1
    # other templates keep moving video
    assert got["b"] == picked["b"]


def test_photo_dump_stills_repeat_on_a_rerender():
    first = _photo_dump_and_karaoke([], [take(ARTIST), take(OTHER)])[2]
    again = _photo_dump_and_karaoke([], [take(ARTIST), take(OTHER)])[2]
    assert first == again


def test_photo_dump_with_photos_grabs_nothing():
    for takes in ([], [take(ARTIST)]):  # photos only, mixed
        picked, got, grabs = _photo_dump_and_karaoke([PHOTO], takes)
        assert grabs == [] and got == picked
        assert {s.path for s in got["a"]} == {PHOTO}


def test_still_cards_are_never_shown():
    # a 30 s video whose last 12 s are an end screen, short and long, synced or not
    for kw in ({}, {"cuts": [10.0]}, {"sync": 40.0}):
        t = take(ARTIST, stills=[(18.0, 30.0)], **kw)
        for start in (None, 50.0, 70.0):
            for seg in ([60] * 6, [150] * 2):
                shots = pick_shots(clip(start=start, seg=seg), [], [t], Song())["c"]
                for s, frames in zip(shots, seg, strict=True):
                    assert s.offset + frames / 30 <= 18.0 + 1e-6, (kw, start, seg, s.offset)


def test_a_synced_moment_never_opens_or_closes_on_a_sliver_of_another_camera():
    # the video holds the song from 40 s; its camera cuts 0.3 s into segment 2
    # and 0.5 s before the end of segment 3 (song time 52.3 and 55.5)
    cut = take(MV, sync=40.0, cuts=[12.3, 15.5])
    shots = pick_shots(clip(), [], [cut, take(OTHER, other=True)], Song())["c"]
    in_sync = [
        s.take == MV and s.offset == round(50.0 + 2 * k - 40.0, 3) for k, s in enumerate(shots)
    ]
    assert in_sync[0] and not in_sync[1] and not in_sync[2]
    # a camera cut in the middle of a segment is the video's own edit and stays
    mid = take(MV, sync=40.0, cuts=[11.0])
    shots = pick_shots(clip(), [], [mid], Song())["c"]
    assert shots[0].offset == 10.0


def test_a_close_up_is_never_followed_by_the_same_member_wide():
    solo = Take(ARTIST, length=60.0, aspect=16 / 9, views=[View("singer", Path("singer.mp4"))])
    shots = pick_shots(clip(start=None, seg=[60] * 8), [], [solo], Song(vocals=[(0.0, 100.0)]))
    for a, b in zip(shots["c"], shots["c"][1:], strict=False):
        back_out = a.zoom > 1.0 and b.path == a.path and b.zoom == 1.0 and b.layout == FILL
        assert not back_out, shots["c"]


def test_while_someone_sings_the_whole_frame_comes_between_people_shots():
    shots = pick_shots(clip(seg=[60] * 9, start=0.0), [], [BAND], Song(vocals=[(0.0, 100.0)]))
    shots = shots["c"]
    whole = [s for s in shots if s.layout == FIT]
    assert whole and all(s.path == ARTIST and not s.face for s in whole)  # the full picture
    run = 0
    for s in shots:
        run = run + 1 if on_member(s) else 0
        assert run <= 2, shots


def test_a_fast_photo_dump_with_few_photos_never_shows_one_twice_in_a_row():
    photos = [Path("a.jpg"), Path("b.jpg"), Path("c.jpg")]
    reqs = [ClipRequest("d", "photo_dump", [15] * 24, 0.0)]  # 24 pictures of 0.5 s
    shots = pick_shots(reqs, photos, [take(ARTIST)], Song())["d"]
    paths = [s.path for s in shots]
    assert set(paths) == set(photos)
    assert all(a != b for a, b in zip(paths, paths[1:], strict=False))


def test_key_moments_of_a_synced_take_are_in_its_hook_choruses_and_drops():
    from offbeat_render.shots import KEY_MIN, key_moments

    # the take holds the song from 40 s; the chorus is 60-70 s, a drop at 85 s
    band = Take(
        ARTIST,
        length=60.0,
        aspect=16 / 9,
        views=[View("singer", Path("singer.mp4")), View("bass", Path("bass.mp4"))],
        sync=40.0,
        cuts=[22.0, 26.0, 46.0],
        stills=[(50.0, 60.0)],
    )
    song = Song(hot=[(60.0, 70.0), (85.0, 89.0)])
    shots = key_moments(band, song, 8)
    assert len(shots) >= 3
    for s in shots:
        t = s.offset
        assert 20.0 <= t <= 30.0 or 45.0 <= t <= 49.0  # take time of the hot parts
        assert all(abs(t - c) >= KEY_MIN / 2 for c in band.cuts)  # mid-scene
        assert not band.shows_still(t, t + 0.1)
    # artist and whole frame in turn
    assert shots[0].path == Path("singer.mp4") and shots[0].face
    assert shots[1].path == ARTIST and shots[1].layout == FIT


def test_key_moments_of_an_unsynced_take_spread_over_its_scenes():
    from offbeat_render.shots import key_moments

    t = take(ARTIST, length=100.0, cuts=[float(c) for c in range(10, 100, 10)])
    shots = key_moments(t, Song(hot=[(0.0, 5.0)]), 4)
    offsets = [s.offset for s in shots]
    assert offsets == sorted(offsets) and offsets[0] < 20 and offsets[-1] > 80
    assert all(abs(o % 10 - 5) < 1e-6 for o in offsets)  # the middle of each scene


def test_photo_dump_mixes_photos_and_key_moment_stills():
    key = [Path("key000.jpg"), Path("key001.jpg"), Path("key002.jpg")]
    reqs = [ClipRequest("d", "photo_dump", [15] * 12, 0.0), ClipRequest("b", "base", SEG, 0.0)]
    got = pick_shots(reqs, [PHOTO], [take(ARTIST)], Song(), key_stills=key)
    dump = {s.path for s in got["d"]}
    assert dump == {PHOTO, *key}
    # other templates close on an uploaded photo, never a key still
    assert got["b"][-1].path == PHOTO and not dump - {PHOTO} & {s.path for s in got["b"]}


def test_without_videos_there_are_no_key_shots():
    from offbeat_render.shots import key_shots

    assert key_shots([], Song(hot=[(0.0, 10.0)])) == []


def _stage_and_crowd(**kw) -> Take:
    """A 60 s take with 6 scenes of 10 s: the band is seen only in 10-20 s and 40-50 s."""
    seen = ((10.0, 20.0), (40.0, 50.0))
    return take(
        ARTIST,
        length=60.0,
        aspect=16 / 9,
        cuts=[10.0, 20.0, 30.0, 40.0, 50.0],
        views=[View("singer", Path("singer.mp4"), seen), View("bass", Path("bass.mp4"), seen)],
        **kw,
    )


def _on_band(s: Shot, seconds: float = 0.0) -> bool:
    return (
        10.0 <= s.offset
        and s.offset + seconds <= 20.0
        or (40.0 <= s.offset and s.offset + seconds <= 50.0)
    )


def test_key_moments_come_from_when_the_band_is_seen():
    from offbeat_render.shots import key_moments

    shots = key_moments(_stage_and_crowd(), Song(), 8)
    assert shots and all(_on_band(s) for s in shots)
    # a synced take whose hot part is the audience: the band elsewhere instead
    synced = _stage_and_crowd(sync=0.0)
    shots = key_moments(synced, Song(hot=[(20.0, 40.0)]), 8)
    assert shots and all(_on_band(s) for s in shots)
    # nobody seen anywhere: the take is still used
    empty = take(ARTIST, length=60.0, views=[View("singer", Path("singer.mp4"), ())])
    assert key_moments(empty, Song(), 4)


def test_footage_off_its_moment_shows_the_band():
    reqs = [ClipRequest(f"c{i}", "base", SEG, None) for i in range(6)]
    got = pick_shots(reqs, [], [_stage_and_crowd()], Song())
    shots = [s for row in got.values() for s in row]
    assert shots and all(_on_band(s, 2.0) for s in shots)


def test_a_synced_moment_of_the_audience_gives_way_to_other_footage():
    crowd = _stage_and_crowd(sync=0.0)
    other = take(OTHER, length=30.0)
    # 22-30 s of the song is the audience in the synced take
    got = pick_shots(clip(start=22.0), [], [crowd, other], Song())["c"]
    assert all(s.take == OTHER or _on_band(s, 2.0) for s in got)
    # while it is the only footage, it still plays its own moment
    got = pick_shots(clip(start=22.0), [], [crowd], Song())["c"]
    assert [s.offset for s in got] == [22.0, 24.0, 26.0, 28.0]
