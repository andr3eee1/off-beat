"""Face framing with a fake finder: no real faces or recognition model needed."""

import shutil
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from offbeat_api import faces
from offbeat_api.faces import Face, Shot, Upload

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


class RedFinder:
    """Takes the red square in a picture as the only face."""

    def faces(self, image):
        red = (image[:, :, 2] > 150) & (image[:, :, 0] < 100) & (image[:, :, 1] < 100)
        ys, xs = np.nonzero(red)
        if len(xs) < 50:
            return []
        h, w = image.shape[:2]
        return [Face(xs.mean() / w, ys.mean() / h, np.ptp(xs) / w, np.ptp(ys) / h)]


def picture(x, w=640, h=360):
    image = np.full((h, w, 3), 90, np.uint8)
    if x is not None:
        image[140:200, x : x + 60] = (0, 0, 255)
    return image


def write(path, image):
    cv2.imencode(path.suffix, image)[1].tofile(path)
    return path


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
    group = photo(face(0.2, size=0.05, person=ANA), face(0.8, size=0.3, person=BOB))
    artist = faces.find_artist([photo(face(0.5, person=ANA)), group])
    assert artist == pytest.approx(ANA)
    assert faces.artist_track(group, artist)[0][1].x == 0.2


def test_largest_face_when_nobody_repeats():
    group = photo(face(0.2, size=0.05, person=ANA), face(0.8, size=0.3, person=BOB))
    assert faces.find_artist([group]) is None
    assert faces.artist_track(group, None)[0][1].x == 0.8


def test_upload_without_the_artist_uses_its_largest_face():
    assert faces.artist_track(photo(face(0.3, person=BOB)), ANA)[0][1].x == 0.3


def test_face_seen_only_for_a_moment_is_ignored():
    assert faces.artist_track(video([face(0.9)], *[[]] * 19), None) == []
    assert faces.artist_track(photo(), None) == []


# -- files ----------------------------------------------------------------------


def test_photos_are_cropped_around_the_face(tmp_path):
    side = write(tmp_path / "side.png", picture(560))
    middle = write(tmp_path / "middle.jpg", picture(290))
    empty = write(tmp_path / "empty.jpg", picture(None))
    broken = tmp_path / "broken.jpg"
    broken.write_bytes(b"\xff\xd8nope")
    media = [side, middle, empty, broken]

    result = faces.frame_media(media, tmp_path / "framed", RedFinder)
    assert result[1:] == media[1:]
    assert result[0] != side
    framed = faces.read_image(result[0])
    assert framed.shape == (faces.HEIGHT, faces.WIDTH, 3)
    found = RedFinder().faces(framed)[0]
    assert found.x + found.w / 2 < 0.95


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_video_keeps_a_moving_face_in_the_picture(tmp_path):
    src = tmp_path / "walk.mp4"
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "640x360"]
    cmd += ["-r", "30", "-i", "-", "-pix_fmt", "yuv420p", str(src)]
    frames = b"".join(picture(round(580 * i / 119)).tobytes() for i in range(120))
    subprocess.run(cmd, input=frames, check=True)

    [out] = faces.frame_media([src], tmp_path / "framed", RedFinder)
    assert out != src
    upload = faces.scan(out, RedFinder())
    assert (upload.width, upload.height) == (faces.WIDTH, faces.HEIGHT)
    assert len(upload.shots) == 16
    for shot in upload.shots:
        [f] = shot.faces
        assert f.w > 0.25  # the whole square, not a slice of it


def test_detector_model_loads_and_finds_nothing_in_a_blank_picture():
    assert faces.Finder().faces(picture(None)) == []


def test_no_recognition_model_still_finds_faces(monkeypatch):
    def offline():
        raise OSError("offline")

    monkeypatch.setattr(faces, "fetch_sface", offline)
    finder = faces.Finder()
    assert finder.prints(picture(None), np.zeros((2, 15))) == [None, None]


# -- running next to the audio analysis --------------------------------------------


def test_failure_and_off_switch_keep_the_originals(tmp_path, monkeypatch):
    media = [Path("a.jpg")]

    def boom(*_, **__):
        raise RuntimeError("boom")

    monkeypatch.setattr(faces, "frame_media", boom)
    assert faces.start(media, tmp_path).result() == media

    monkeypatch.setenv("OFFBEAT_FACES", "0")
    assert faces.start(media, tmp_path).future is None


def test_timeout_keeps_what_is_ready_and_starts_nothing_new(tmp_path, monkeypatch):
    media = [Path("slow.mp4"), Path("later.mp4"), Path("quick.jpg")]
    cropped = []

    def crop_video(path, *_):
        cropped.append(path.name)
        time.sleep(0.5)
        return Path("framed.mp4")

    monkeypatch.setattr(faces, "WORKERS", 1)
    monkeypatch.setattr(faces, "Finder", RedFinder)
    monkeypatch.setattr(faces, "scan", lambda *_: photo(face(0.9)))
    monkeypatch.setattr(faces, "crop_photo", lambda *_: Path("framed.jpg"))
    monkeypatch.setattr(faces, "crop_video", crop_video)
    framing = faces.start(media, tmp_path)
    assert framing.result(wait=0.2) == [media[0], media[1], Path("framed.jpg")]
    framing.future.result()
    assert cropped == ["slow.mp4"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_long_video_is_kept_up_to_the_limit(tmp_path, monkeypatch):
    src = tmp_path / "long.mp4"
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=gray:s=640x360:r=30:d=5"]
    cmd += ["-vf", "drawbox=x=560:y=140:w=60:h=60:color=red:t=fill", "-pix_fmt", "yuv420p"]
    subprocess.run([*cmd, str(src)], check=True)

    for limit, shots in [(60.0, 20), (3.0, 12)]:
        monkeypatch.setattr(faces, "seconds_each", lambda _, limit=limit: limit)
        [out] = faces.frame_media([src], tmp_path / f"framed{shots}", RedFinder)
        upload = faces.scan(out, RedFinder())
        assert len(upload.shots) == shots
        assert all(shot.faces for shot in upload.shots)


def test_videos_share_the_time_budget():
    video, photo_file = Path("a.mp4"), Path("b.jpg")
    assert faces.seconds_each([video, photo_file]) == 60
    assert faces.seconds_each([video, video]) == 30
    assert faces.seconds_each([video] * 10) == 20
    assert faces.seconds_each([photo_file]) == 60
