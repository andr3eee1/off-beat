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
