import json
from pathlib import Path

from conftest import ff, needs_ffmpeg
from offbeat_render import footage
from offbeat_render.footage import Take, View


def test_view_seen_ranges_with_slack():
    v = View("bass", Path("b.mp4"), ((0.0, 10.0), (20.0, 30.0)))
    assert v.visible(2.0, 10.2)
    assert not v.visible(8.0, 12.0)
    assert View("x", Path("x.mp4")).visible(100.0, 200.0)


def test_take_scenes():
    t = Take(Path("a.mp4"), length=30.0, cuts=[10.0, 20.0])
    assert t.scenes() == [(0.0, 10.0), (10.0, 20.0), (20.0, 30.0)]
    assert t.steady(11.0, 19.0) and not t.steady(9.0, 11.0)
    assert t.scene(25.0) == (20.0, float("inf"))


@needs_ffmpeg
def test_load_reads_views_relative_to_the_tags_file_lead_first(assets):
    tags = json.loads((assets / "tags.json").read_text())
    tags["media"]["wide.mp4"]["views"]["drums"] = {"file": "views/missing.mp4"}
    (take,) = footage.load([assets / "wide.mp4"], tags, assets)
    assert [v.name for v in take.views] == ["singer", "bass"]
    assert take.views[0].path == assets / "views/singer.mp4"
    assert take.wide and abs(take.length - 40.0) < 0.1
    assert not take.other


@needs_ffmpeg
def test_untagged_video_is_a_take_of_its_whole_file(assets):
    (take,) = footage.load([assets / "views/singer.mp4"], None)
    assert take.views == [] and not take.wide


@needs_ffmpeg
def test_scene_cuts_are_found(tmp_path):
    a, b, out = tmp_path / "a.mp4", tmp_path / "b.mp4", tmp_path / "ab.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=6", str(a))
    ff("-f", "lavfi", "-i", "color=c=red:s=320x240:r=25:d=6", str(b))
    ff(
        "-i",
        str(a),
        "-i",
        str(b),
        "-filter_complex",
        "[0:v][1:v]concat=n=2:v=1[v]",
        "-map",
        "[v]",
        str(out),
    )
    cuts = footage.scene_cuts(out)
    assert any(abs(c - 6.0) < 0.1 for c in cuts)
    (take,) = footage.load([out], None)
    assert take.cuts == cuts


def test_others_and_split_media():
    tags = {"media": {"crowd.mp4": {"subject": "other"}, "me.jpg": {"subject": "artist"}}}
    media = [Path("me.jpg"), Path("crowd.mp4"), Path("x.mp4")]
    assert footage.others(media, tags) == {Path("crowd.mp4")}
    assert footage.split_media(media) == ([Path("me.jpg")], [Path("crowd.mp4"), Path("x.mp4")])


def test_still_cards_need_a_long_unchanged_picture():
    moving = [(i / 25, 1.0) for i in range(250)]
    card = [(10 + i / 25, 0.0) for i in range(100)]  # 4 s of one picture
    blip = [(14.0, 0.5)]  # a keyframe inside the card is not a cut in it
    card2 = [(14.04 + i / 25, 0.0) for i in range(50)]
    assert footage.still_cards(moving + card + blip + card2) == [(9.96, 16.04)]
    calm = [(i / 25, 0.0 if i % 25 else 1.0) for i in range(250)]  # still for under 1 s at a time
    assert footage.still_cards(calm) == []
    # a video that is still from start to end is all there is to show
    assert footage.still_cards([(i / 25, 0.0) for i in range(250)]) == []


def test_take_live_ranges_leave_out_still_cards():
    t = Take(Path("a.mp4"), length=30.0, cuts=[10.0], stills=[(24.0, 30.0)])
    assert t.live(t.scenes()) == [(0.0, 10.0), (10.0, 24.0)]
    assert t.shows_still(20.0, 25.0) and not t.shows_still(20.0, 24.0)


@needs_ffmpeg
def test_an_end_screen_is_found_as_a_still_card(tmp_path):
    a, b, out = tmp_path / "a.mp4", tmp_path / "b.mp4", tmp_path / "ab.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=9", str(a))
    ff("-f", "lavfi", "-i", "color=c=red:s=320x240:r=25:d=4", str(b))
    ff(
        "-i",
        str(a),
        "-i",
        str(b),
        "-filter_complex",
        "[0:v][1:v]concat=n=2:v=1[v]",
        "-map",
        "[v]",
        str(out),
    )
    (take,) = footage.load([out], None)
    ((start, end),) = take.stills
    assert abs(start - 9.0) < 0.1 and abs(end - 13.0) < 0.1
    assert take.live([(0.0, take.length)]) == [(0.0, start)]


def test_band_is_when_some_member_is_seen():
    from offbeat_render.footage import Take

    assert Take(Path("a.mp4"), length=60.0).band() is None  # no views: render cannot tell
    t = Take(
        Path("a.mp4"),
        length=60.0,
        views=[
            View("singer", Path("s.mp4"), ((0.0, 10.0), (30.0, 40.0))),
            View("bass", Path("b.mp4"), ((9.0, 20.0),)),
        ],
    )
    assert t.band() == [(0.0, 20.25), (29.75, 40.25)]
    assert t.crowd(22.0, 28.0) and t.crowd(45.0, 50.0)
    assert not t.crowd(5.0, 15.0) and not t.crowd(18.0, 21.0)
    whole = Take(Path("a.mp4"), length=60.0, views=[View("singer", Path("s.mp4"))])
    assert whole.band() == [(0.0, 60.0)] and not whole.crowd(45.0, 50.0)
