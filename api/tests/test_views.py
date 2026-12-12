"""Views of the band members, with made-up faces and red squares for faces."""

import shutil

import numpy as np
import pytest
from offbeat_api import faces, framing, views
from offbeat_api.faces import Face, Shot, Upload
from red import RedFinder, video

ANA = np.array([1.0, 0.0, 0.0])
BOB = np.array([0.0, 1.0, 0.0])
CAT = np.array([0.0, 0.0, 1.0])
W, H = 1920, 1080
CROP_W = faces.crop_size(W, H)[0]

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def face(x, person=None, size=0.1):
    return Face(x, 0.4, size, size * W / H, person)


def band(*per_shot, cuts=(), size=(W, H)):
    shots = [Shot(i * faces.SAMPLE_SEC, list(found)) for i, found in enumerate(per_shot)]
    return Upload(*size, shots, list(cuts))


def at(view, sec):
    return float(np.interp(sec, view.times, view.left))


def shows(view, sec, x, size=0.1):
    left = at(view, sec)
    return left <= (x - size / 2) * W and (x + size / 2) * W <= left + CROP_W


# -- who gets a view -------------------------------------------------------------


def test_every_member_gets_a_view_and_the_largest_leads():
    upload = band(*[[face(0.2, BOB), face(0.5, ANA, 0.15), face(0.85, CAT)]] * 40)
    found = views.plan(upload, None)
    assert [v.name for v in found] == ["singer", "member_2", "member_3"]
    assert shows(found[0], 5, 0.5, 0.15)
    assert {shows(v, 5, 0.2) for v in found[1:]} == {True, False}
    assert {shows(v, 5, 0.85) for v in found[1:]} == {True, False}
    assert all(v.seen == [(0.0, 10.0)] for v in found)


def test_the_artist_leads_even_when_smaller():
    upload = band(*[[face(0.2, ANA), face(0.7, BOB, 0.15)]] * 40)
    assert shows(views.plan(upload, ANA)[0], 5, 0.2)


def test_members_are_recognised_after_a_camera_cut():
    """The same place in the picture is someone else after the cut."""
    first, second = [face(0.2, ANA, 0.15), face(0.8, BOB)], [face(0.2, BOB), face(0.8, ANA, 0.15)]
    upload = band(*[first] * 20, *[second] * 20, cuts=[4.9])
    lead, other = views.plan(upload, None)
    assert shows(lead, 2, 0.2, 0.15) and shows(lead, 8, 0.8, 0.15)
    assert shows(other, 2, 0.8) and shows(other, 8, 0.2)
    # it jumps on the cut instead of gliding there
    assert at(lead, 4.89) == pytest.approx(at(lead, 0))
    assert at(lead, 4.9) == pytest.approx(at(lead, 9))
    assert lead.seen == [(0.0, 10.0)]


def test_a_face_seen_for_a_moment_gets_no_view():
    upload = band(*[[face(0.2, ANA), face(0.8, BOB)]] * 4, *[[face(0.2, ANA)]] * 80)
    assert [v.name for v in views.plan(upload, None)] == ["singer"]


def test_small_faces_behind_a_member_are_left_out():
    upload = band(*[[face(0.2, ANA, 0.3), face(0.8, BOB, 0.05)]] * 40)
    assert [v.name for v in views.plan(upload, None)] == ["singer"]


def test_a_member_is_followed_between_the_looks_that_recognise_them():
    shots = [
        [face(0.2, ANA if i % 4 == 0 else None), face(0.8, BOB if i % 4 == 0 else None)]
        for i in range(40)
    ]
    found = views.plan(band(*shots), None)
    assert [v.seen for v in found] == [[(0.0, 10.0)]] * 2


def test_a_face_survives_a_close_up():
    """Render zooms 1.4 times into the middle of a view."""
    for x in (0.25, 0.4, 0.62, 0.75):
        [lead] = views.plan(band(*[[face(x, ANA, 0.15)]] * 40), None)
        edge = CROP_W * (1 - 1 / views.CLOSE_UP) / 2
        assert at(lead, 5) + edge <= (x - 0.075) * W
        assert (x + 0.075) * W <= at(lead, 5) + CROP_W - edge


def test_only_close_ups_get_more_room():
    near, far = [face(0.5, ANA, 0.25)], [face(0.4, ANA, 0.1)]
    [lead] = views.plan(band(*[far] * 20, *[near] * 20, cuts=[4.9]), None)
    assert lead.tight == [(4.9, 10.0)]
    once = band(*[far] * 20, *[near] * 4, *[far] * 16)
    assert views.plan(once, None)[0].tight == []


def test_close_ups_of_others_are_in_the_lead_view():
    upload = band(
        *[[face(0.3, ANA)]] * 40,
        *[[face(0.7, BOB)]] * 20,
        *[[face(0.7, BOB, 0.25)]] * 20,
        cuts=[9.9, 14.9],
    )
    lead, other = views.plan(upload, ANA)
    assert other.seen == [(9.9, 14.9)] and other.tight == []
    assert lead.seen == [(0.0, 9.9), (14.9, 20.0)] and lead.tight == [(14.9, 20.0)]
    assert shows(lead, 18, 0.7, 0.25)


def test_the_lead_view_goes_back_to_the_middle_when_nobody_is_seen():
    """In one long scene: one look at a face at the side must not hold the crop there."""
    nobody = [[]] * 40
    upload = band(*nobody, *[[face(0.15, ANA)]] * 14, *nobody)
    [lead] = views.plan(upload, None)
    middle = (W - CROP_W) / 2
    assert at(lead, 2) == at(lead, 9) == at(lead, 15) == at(lead, 22) == pytest.approx(middle)
    assert shows(lead, 10.25, 0.15) and shows(lead, 13, 0.15)


def test_faces_that_cannot_be_told_apart_give_one_view():
    upload = band(*[[face(0.2), face(0.8, size=0.3)]] * 40)
    [lead] = views.plan(upload, None)
    assert shows(lead, 5, 0.8, 0.3)


def test_no_view_when_the_middle_crop_is_fine():
    assert views.plan(band(*[[face(0.5, ANA)]] * 40), None) == []
    assert views.plan(band(*[[]] * 40), None) == []


def test_an_upright_video_has_one_picture_in_it():
    upload = band(*[[face(0.2, ANA, 0.3), face(0.8, BOB)]] * 40, size=(1080, 1440))
    assert len(views.plan(upload, None)) == 1


# -- when they are seen ------------------------------------------------------------


def test_seen_leaves_out_the_time_a_member_is_away():
    here = [face(0.2, ANA, 0.15), face(0.8, BOB)]
    away = [face(0.2, ANA, 0.15)]
    upload = band(*[here] * 20, *[away] * 20, *[here] * 5, *[away] * 2, *[here] * 13)
    _, other = views.plan(upload, None)
    assert other.seen == [(0.0, 4.75), (10.0, 15.0)]  # the short miss is filled in


def test_the_lead_view_covers_what_nobody_else_does():
    """No one for 5 s, then BOB alone in his own view, then a stranger for 2 s."""
    upload = band(
        *[[face(0.2, ANA)]] * 20,
        *[[]] * 20,
        *[[face(0.8, BOB)]] * 20,
        *[[face(0.7, CAT)]] * 8,
        cuts=[4.9, 9.9, 14.9],
    )
    lead, other = views.plan(upload, ANA)
    assert other.seen == [(9.9, 14.9)]
    assert lead.seen == [(0.0, 9.9), (14.9, 17.0)]
    assert at(lead, 7) == pytest.approx((W - CROP_W) / 2)
    assert shows(lead, 16, 0.7)


def test_seen_stops_at_the_camera_cut():
    upload = band(*[[face(0.2, ANA)]] * 20, *[[face(0.5, BOB)]] * 20, cuts=[4.9])
    lead, other = views.plan(upload, ANA)
    assert lead.seen == [(0.0, 4.9)]
    assert other.seen == [(4.9, 10.0)]


# -- the path of the crop ------------------------------------------------------------


def test_crop_follows_a_walking_member():
    xs = [0.1 + 0.8 * i / 79 for i in range(80)]
    [lead] = views.plan(band(*[[face(x, ANA)] for x in xs]), None)
    assert len(lead.times) < 40
    assert all(shows(lead, i * 0.25, x, 0.08) for i, x in enumerate(xs))


def test_path_expression_stays_small_for_a_whole_song():
    times = np.arange(0, 240, 0.25)
    pixels = 600 + 300 * np.sin(times / 5)
    keep = views.thin(times, pixels, np.zeros_like(pixels))
    assert np.abs(np.interp(times, times[keep], pixels[keep]) - pixels).max() <= 1.01
    assert len(keep) < len(times) / 2


# -- files -------------------------------------------------------------------------


def length(path):
    import cv2

    capture = cv2.VideoCapture(str(path))
    return capture.get(cv2.CAP_PROP_FRAME_COUNT) / capture.get(cv2.CAP_PROP_FPS)


def stats(path):
    """(seconds, left edge of the square) of each frame of a view, None if not whole."""
    import cv2

    capture = cv2.VideoCapture(str(path))
    out = []
    while (read := capture.read())[0]:
        found = RedFinder().faces(read[1])
        out.append(found[0].w if found else 0.0)
    return out


@needs_ffmpeg
def test_view_is_as_long_as_the_video_and_keeps_the_face(tmp_path):
    src = video(tmp_path / "walk.mp4", [round(580 * i / 239) for i in range(240)])
    found = framing.Found()
    assert framing.frame_media([src], tmp_path / "framed", RedFinder, found=found) == [src]
    [(view, file)] = found.views[0]
    assert view.seen == [(0.0, 8.0)]
    assert length(file) == pytest.approx(length(src), abs=0.05)
    upload = faces.scan(file, RedFinder())
    assert upload.height / upload.width == pytest.approx(16 / 9, abs=0.02)
    # the whole square on every frame, up to the last look
    assert min(stats(file)[:232]) > 0.25


@needs_ffmpeg
def test_close_up_shows_more_of_the_sides(tmp_path):
    src = video(tmp_path / "near.mp4", [290] * 60)
    out = {}
    for name, tight in (("plain", []), ("near", [(0.0, 1.0)])):
        view = views.View(name, [], np.zeros(1), np.array([219.0]), np.zeros(1), tight)
        [file] = views.write(src, [view], tmp_path, 640, 360)
        out[name] = stats(file)
    assert len(out["near"]) == len(out["plain"]) == 60
    assert out["near"][10] == pytest.approx(out["plain"][10] / views.CLOSE_UP, abs=0.02)
    assert out["near"][50] == pytest.approx(out["plain"][50], abs=0.01)


@needs_ffmpeg
def test_crop_jumps_on_the_exact_frame_of_the_cut(tmp_path):
    src = video(tmp_path / "cut.mp4", [(40, 60)] * 100 + [(540, 200)] * 110)
    found = framing.Found()
    framing.frame_media([src], tmp_path / "framed", RedFinder, found=found)
    [(view, file)] = found.views[0]
    assert view.seen == [(0.0, 7.0)]
    widths = stats(file)
    assert len(widths) == 210 and min(widths) > 0.25


@needs_ffmpeg
def test_view_keeps_time_when_the_picture_starts_late(tmp_path):
    """Second 0 is the start of the file, for render as well as here."""
    import subprocess

    plain = video(tmp_path / "plain.mp4", [(40, 60)] * 60 + [(540, 200)] * 60)
    src = tmp_path / "late.mkv"
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=440:d=5"]
    cmd += ["-itsoffset", "0.5", "-i", str(plain), "-map", "1:v", "-map", "0:a", "-c:v", "copy"]
    subprocess.run([*cmd, str(src)], check=True)
    found = framing.Found()
    framing.frame_media([src], tmp_path / "framed", RedFinder, found=found)
    [(_, file)] = found.views[0]
    widths = stats(file)
    # 0.5 s of the first picture, then the 4 s; ffmpeg versions round the end differently
    assert len(widths) in (135, 136)
    assert min(widths) > 0.25


@needs_ffmpeg
def test_stop_ends_a_running_encode(tmp_path):
    import threading

    src = video(tmp_path / "a.mp4", [540] * 300)
    stop = threading.Event()
    stop.set()
    plans = views.plan(band(*[[face(0.9, ANA)]] * 40, size=(640, 360)), None)
    with pytest.raises(faces.Stopped):
        views.run(
            ["ffmpeg", "-v", "error", "-re", "-i", str(src), "-f", "null", "-"],
            tmp_path / "log",
            stop,
        )
    assert plans
