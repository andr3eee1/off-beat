from pathlib import Path

import pytest
from conftest import ff, frame_rgb, needs_ffmpeg, probe, probe_image
from offbeat_render.ffmpeg import (
    FILL,
    FIT,
    SPLIT,
    Shot,
    build_command,
    compose_poster,
    grab_still,
    render_clip,
)
from offbeat_render.timeline import ClipPlan


def _graph(cmd: list[str]) -> str:
    return cmd[cmd.index("-filter_complex", 6) + 1]


def test_split_decodes_every_view_at_the_same_offset():
    views = (Path("a.mp4"), Path("b.mp4"), Path("c.mp4"))
    shot = Shot(views[0], 3.5, SPLIT, split=views)
    cmd = build_command(ClipPlan([0.0, 2.0]), Path("t.wav"), [shot], Path("o.mp4"), punches={})
    assert [cmd[i + 1] for i, a in enumerate(cmd) if a == "-i"] == [
        "a.mp4",
        "b.mp4",
        "c.mp4",
        "t.wav",
    ]
    assert cmd.count("3.500") == 3
    assert "vstack=inputs=3" in _graph(cmd)
    assert "-map" in cmd and "3:a" in cmd


def test_cuts_are_on_the_planned_frames_and_punches_follow_them():
    plan = ClipPlan([0.0, 1.0, 2.5])
    view = Shot(Path("singer.mp4"), source=Path("b.mp4"))
    cmd = build_command(plan, Path("t.wav"), [Path("a.png"), view], Path("o.mp4"))
    g = _graph(cmd)
    assert "trim=end_frame=30" in g and "trim=end_frame=45" in g
    assert "between(in,30,35)" in g
    assert cmd[cmd.index("-frames:v") + 1] == "75"


def test_no_zoom_without_a_face():
    plan = ClipPlan([0.0, 1.0, 2.5])
    shots = [Path("a.png"), Shot(Path("b.mp4"), zoom=1.4)]
    g = _graph(build_command(plan, Path("t.wav"), shots, Path("o.mp4")))
    assert "zoompan" not in g and "crop=iw/1.400" not in g


@needs_ffmpeg
@pytest.mark.parametrize(
    ("shot", "middle", "top"),
    [
        ("view", "blue", "blue"),
        ("fit", "yellow", "dark"),
        ("split", "blue", "blue"),
        ("photo", "red", "red"),
    ],
)
def test_layouts_render_full_size(assets, tmp_path, shot, middle, top):
    singer, bass = assets / "views/singer.mp4", assets / "views/bass.mp4"
    shots = {
        "view": Shot(singer, 1.0, FILL, zoom=1.4, source=assets / "wide.mp4"),
        "fit": Shot(assets / "wide.mp4", 1.0, FIT),
        "split": Shot(singer, 1.0, SPLIT, split=(singer, bass)),
        "photo": Shot(assets / "photo.png"),
    }
    out = render_clip(
        ClipPlan([0.0, 1.0]), assets / "track.wav", [shots[shot]], tmp_path / "c.mp4", punches={}
    )
    info = probe(Path(out["path"]))
    assert (info["width"], info["height"], info["frames"]) == (1080, 1920, 30)
    colors = {"blue": (0, 0, 255), "yellow": (255, 255, 0), "red": (255, 0, 0)}

    def near(rgb, name):
        if name == "dark":
            return 120 < rgb[0] < 235 and rgb[2] < 60  # the blurred copy, darker
        return sum(abs(a - b) for a, b in zip(rgb, colors[name], strict=True)) < 90

    assert near(frame_rgb(Path(out["path"]), 15, 0.5, 0.5 if shot != "split" else 0.25), middle)
    assert near(frame_rgb(Path(out["path"]), 15, 0.5, 0.05), top)
    if shot == "split":
        g = frame_rgb(Path(out["path"]), 15, 0.5, 0.75)
        assert g[1] > 100 and g[0] < 80 and g[2] < 80  # the bass below


@needs_ffmpeg
def test_a_still_is_framed_like_its_shot(assets, tmp_path):
    singer, bass = assets / "views/singer.mp4", assets / "views/bass.mp4"
    fit = grab_still(Shot(assets / "wide.mp4", 3.0, FIT), tmp_path / "fit.jpg")
    split = grab_still(Shot(singer, 3.0, SPLIT, split=(singer, bass)), tmp_path / "split.jpg")
    for still in (fit, split):
        assert probe_image(still) == (1080, 1920)
    y = frame_rgb(fit, 0, 0.5, 0.5)
    assert y[0] > 200 and y[1] > 200 and y[2] < 80  # the wide frame across the middle
    assert frame_rgb(fit, 0, 0.5, 0.05)[0] < 235  # over its darker blurred copy
    assert frame_rgb(split, 0, 0.5, 0.25)[2] > 200 and frame_rgb(split, 0, 0.5, 0.75)[1] > 100


def test_the_poster_joins_after_the_overlay_and_punches():
    plan = ClipPlan([0.0, 3.0, 6.0, 8.0])
    view = Shot(Path("singer.mp4"), source=Path("b.mp4"))
    cmd = build_command(
        plan, Path("t.wav"), [view, view, Path("poster.jpg")], Path("o.mp4"), "hue=s=0", poster=True
    )
    g = _graph(cmd)
    assert "[v0][v1]concat=n=2" in g and "hue=s=0,format=yuv420p[body]" in g
    assert "[body][v2]concat=n=2" in g
    assert "between(in,180" not in g  # no punch into the poster


@needs_ffmpeg
def test_a_landscape_poster_is_shown_whole_over_its_blur(tmp_path):
    src = tmp_path / "poster.png"
    # magenta with a cyan stripe on each side edge, like title text running to the edges
    ff(
        "-f",
        "lavfi",
        "-i",
        "color=c=magenta:s=1600x900",
        "-vf",
        "drawbox=x=0:y=0:w=40:h=ih:color=cyan:t=fill,drawbox=x=iw-40:y=0:w=40:h=ih:color=cyan:t=fill",
        "-frames:v",
        "1",
        str(src),
    )
    out = compose_poster(src, tmp_path / "poster.jpg")
    assert probe_image(out) == (1080, 1920)
    for x in (0.005, 0.995):  # both edges are in the picture: nothing cropped
        r, g, b = frame_rgb(out, 0, x, 0.5)
        assert r < 80 and g > 180 and b > 180
    r, g, b = frame_rgb(out, 0, 0.5, 0.5)
    assert r > 200 and g < 60 and b > 200
    r, g, b = frame_rgb(out, 0, 0.5, 0.05)  # above it: the darker blurred copy
    assert r < 235 and b < 235
