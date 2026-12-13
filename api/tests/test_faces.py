"""Face framing with a fake finder: no real faces or recognition model needed."""

import numpy as np
import pytest
from offbeat_api import faces
from offbeat_api.faces import Face, Shot, Upload
from red import picture

ANA = np.array([1.0, 0.0])
BOB = np.array([0.0, 1.0])
W, H = 1920, 1080
CROP_W = faces.crop_size(W, H)[0]


def face(x, y=0.5, size=0.1, person=None):
    return Face(x, y, size, size * W / H, person)


def photo(*found):
    return Upload(W, H, [Shot(0.0, list(found))])


def video(*per_shot):
    return Upload(W, H, [Shot(i * 0.25, list(found)) for i, found in enumerate(per_shot)])


def visible(f, left):
    return left <= (f.x - f.w / 2) * W and (f.x + f.w / 2) * W <= left + CROP_W


# -- where the crop goes --------------------------------------------------------


@pytest.mark.parametrize("x", [0.08, 0.3, 0.7, 0.92])
def test_face_near_the_edge_is_fully_visible(x):
    f = face(x)
    _, left, _ = faces.plan_crop([(0.0, f)], W, H)
    assert visible(f, left[0])
    assert 0 <= left[0] <= W - CROP_W


@pytest.mark.parametrize("x", [0.45, 0.5, 0.55])
def test_face_already_in_the_middle_crop_changes_nothing(x):
    assert faces.plan_crop([(0.0, face(x))], W, H) is None


def test_crop_moves_only_as_far_as_needed():
    _, left, _ = faces.plan_crop([(0.0, face(0.7))], W, H)
    centred = 0.7 * W - CROP_W / 2
    assert (W - CROP_W) / 2 < left[0] < centred


def test_face_too_big_for_the_margins_is_centred():
    _, left, _ = faces.plan_crop([(0.0, face(0.3, size=0.4))], W, H)
    assert left[0] + CROP_W / 2 == pytest.approx(0.3 * W)


def test_tall_picture_moves_up_to_the_face():
    _, left, top = faces.plan_crop([(0.0, Face(0.5, 0.1, 0.2, 0.08))], 1000, 3000)
    assert left[0] == 0
    assert top[0] <= (0.1 - 0.04) * 3000


def test_video_crop_stays_still_for_small_moves():
    track = [(i * 0.25, face(0.8 + 0.02 * (i % 2))) for i in range(40)]
    _, left, _ = faces.plan_crop(track, W, H)
    assert np.ptp(left) == 0


def test_video_crop_follows_the_artist_smoothly():
    track = [(i * 0.25, face(0.1 + 0.8 * i / 39)) for i in range(40)]
    _, left, _ = faces.plan_crop(track, W, H)
    # the median at both ends is off by up to one step of the walk
    slack = 0.8 / 39 * W
    for (_, f), x in zip(track, left, strict=True):
        assert x - slack <= (f.x - f.w / 2) * W
        assert (f.x + f.w / 2) * W <= x + CROP_W + slack
    assert np.abs(np.diff(left)).max() < 0.1 * CROP_W


def test_one_wrong_detection_does_not_move_the_crop():
    track = [(i * 0.25, face(0.8)) for i in range(40)]
    track[20] = (5.0, face(0.1))
    _, left, _ = faces.plan_crop(track, W, H)
    assert np.ptp(left) == 0


# -- who the artist is -----------------------------------------------------------


def test_artist_is_the_person_in_most_uploads():
    group = photo(face(0.2, size=0.2, person=ANA), face(0.8, size=0.3, person=BOB))
    artist = faces.find_artist([photo(face(0.5, person=ANA)), group])
    assert artist == pytest.approx(ANA)
    assert faces.artist_track(group, artist)[0][1].x == 0.2


def test_a_small_artist_behind_someone_is_not_followed():
    shot = photo(face(0.2, size=0.1, person=ANA), face(0.8, size=0.3, person=BOB))
    assert faces.artist_track(shot, ANA)[0][1].x == 0.8


def test_crowds_and_tiny_faces_are_not_followed():
    assert faces.artist_track(photo(*[face(0.1 * i, size=0.05) for i in range(10)]), None) == []
    assert faces.artist_track(photo(face(0.8, size=0.02)), None) == []
    selfie = photo(face(0.8, size=0.2), *[face(0.05 * i, size=0.05) for i in range(10)])
    assert faces.artist_track(selfie, None)[0][1].x == 0.8


def test_crowds_do_not_say_who_the_artist_is():
    crowd = photo(face(0.5, person=BOB), *[face(0.1)] * faces.CROWD)
    assert faces.find_artist([crowd, crowd, photo(face(0.5, person=ANA))]) is None


def test_largest_face_when_nobody_repeats():
    group = photo(face(0.2, size=0.05, person=ANA), face(0.8, size=0.3, person=BOB))
    assert faces.find_artist([group]) is None
    assert faces.artist_track(group, None)[0][1].x == 0.8


def test_upload_without_the_artist_uses_its_largest_face():
    assert faces.artist_track(photo(face(0.3, person=BOB)), ANA)[0][1].x == 0.3


def test_people_without_the_artist_are_the_audience():
    fans = [face(x, person=BOB) for x in (0.2, 0.5, 0.8)]
    assert faces.audience(photo(*fans), ANA)
    assert not faces.audience(photo(*fans[:2]), ANA)
    assert not faces.audience(photo(*fans, face(0.6, person=ANA)), ANA)
    assert not faces.audience(photo(*fans), None)  # may be the band
    assert not faces.audience(photo(), ANA)


def test_a_crowd_is_the_audience_unless_someone_stands_in_front():
    crowd = [face(0.05 + 0.1 * i, size=0.04) for i in range(9)]
    assert faces.audience(photo(*crowd), None)
    assert not faces.audience(photo(*crowd, face(0.5, size=0.2)), None)


def test_a_video_of_crowds_is_the_audience_unless_someone_is_filmed_alone():
    crowd = [face(0.05 + 0.1 * i, size=0.04) for i in range(9)] + [face(0.5, size=0.2)]
    few = [face(x) for x in (0.2, 0.5, 0.8)]
    assert faces.audience(video(*[crowd] * 10, *[few] * 10), None)
    assert not faces.audience(video(*[crowd] * 10, *[few] * 10, *[few[:1]] * 5), None)
    assert not faces.audience(video(*[crowd] * 4, *[few] * 16), None)


def test_face_seen_only_for_a_moment_is_ignored():
    assert faces.artist_track(video([face(0.9)], *[[]] * 19), None) == []
    assert faces.artist_track(photo(), None) == []


# -- what render is told -----------------------------------------------------------


def test_one_look_at_the_artist_is_enough():
    crowd = [face(0.5, size=0.3, person=BOB)]
    assert faces.subject(video(*[crowd] * 19, [face(0.9, size=0.05, person=ANA)]), ANA) == "artist"
    assert faces.subject(video(*[crowd] * 20), ANA) == "other"


def test_unknown_faces_count_as_the_artist():
    assert faces.subject(photo(face(0.5)), ANA) == "artist"
    assert faces.subject(photo(face(0.5, person=BOB)), None) == "artist"
    assert faces.subject(video([], []), None) == "other"


# -- files ----------------------------------------------------------------------


def test_detector_model_loads_and_finds_nothing_in_a_blank_picture():
    assert faces.Finder().faces(picture(None)) == []


def test_no_recognition_model_still_finds_faces(monkeypatch):
    def offline():
        raise OSError("offline")

    monkeypatch.setattr(faces, "fetch_sface", offline)
    finder = faces.Finder()
    assert finder.prints(picture(None), np.zeros((2, 15))) == [None, None]


def test_faces_are_recognised_only_now_and_then(monkeypatch, tmp_path):
    asked = []

    class Finder:
        def faces(self, image, recognize):
            count = 2 if image == 6 else 1
            asked.append(recognize(count))
            return [face(0.5)] * count

    monkeypatch.setattr(faces, "video_size", lambda _: (W, H))
    monkeypatch.setattr(faces, "sample_frames", lambda *_: ((i * 0.25, i) for i in range(9)))
    faces.scan(tmp_path / "a.mp4", Finder())
    assert [i for i, yes in enumerate(asked) if yes] == [0, 4, 6, 7, 8]
