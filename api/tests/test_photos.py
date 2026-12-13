"""Choosing photos, on drawn pictures with the damage added."""

import cv2
import numpy as np
import pytest
from offbeat_api import photos
from test_pipeline import fake_analyze, fake_render, make_client, upload, wait_done


def picture(seed, w=900, h=1200):
    """Boxes of random colours: a different, sharp picture for each seed."""
    rng = np.random.default_rng(seed)
    image = np.full((h, w, 3), rng.integers(40, 200, 3), np.uint8)
    for _ in range(25):
        x, y = int(rng.integers(0, w)), int(rng.integers(0, h))
        size = rng.integers(80, 400, 2)
        color = [int(c) for c in rng.integers(0, 255, 3)]
        cv2.rectangle(image, (x, y), (x + int(size[0]), y + int(size[1])), color, -1)
    return image


def shaken(image, length=25, flip=False):
    line = np.eye(length, dtype=np.float32) / length
    return cv2.filter2D(image, -1, line[::-1] if flip else line)


def moved(image, pixels=12):
    return np.roll(image, pixels, axis=1)


def write(folder, name, image):
    path = folder / name
    cv2.imencode(path.suffix, image)[1].tofile(path)
    return path


def problem(image):
    return photos.look(image).problem


def test_sharp_photo_is_fine():
    assert all(problem(picture(seed)) is None for seed in range(8))


@pytest.mark.parametrize(
    ("damage", "expected"),
    [
        (shaken, "blurred"),
        (lambda im: shaken(im, flip=True), "blurred"),
        (lambda im: cv2.GaussianBlur(im, (0, 0), 6), "blurred"),
        (lambda im: (im * 0.12).astype(np.uint8), "too dark"),
        (lambda im: (im * 0.08 + 234).astype(np.uint8), "washed out"),
    ],
)
def test_damaged_photo_is_recognised(damage, expected):
    assert [problem(damage(picture(seed))) for seed in range(5)] == [expected] * 5


def test_sharp_subject_on_a_soft_background_is_fine():
    image = picture(1)
    soft = cv2.GaussianBlur(image, (0, 0), 12)
    soft[400:850, 250:650] = picture(2)[400:850, 250:650]
    assert problem(soft) is None


def test_stage_photo_with_a_small_light_is_not_too_dark():
    image = np.zeros((1200, 900, 3), np.uint8)
    image[500:800, 300:600] = picture(3)[500:800, 300:600]
    assert problem(image) is None


def test_plain_photo_is_not_called_blurred():
    assert problem(np.full((600, 600, 3), 120, np.uint8)) is None


def test_bad_photos_are_left_out_in_order(tmp_path):
    good = [write(tmp_path, f"good{i}.jpg", picture(i)) for i in range(6)]
    blurred = write(tmp_path, "blurred.jpg", shaken(picture(20)))
    dark = write(tmp_path, "dark.png", (picture(21) * 0.1).astype(np.uint8))
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"not looked at")
    media = [blurred, *good[:3], video, dark, *good[3:]]
    assert photos.pick(media) == [*good[:3], video, *good[3:]]


def test_best_photo_of_a_burst_stays(tmp_path):
    good = [write(tmp_path, f"good{i}.jpg", picture(i)) for i in range(5)]
    soft = cv2.GaussianBlur(picture(0), (0, 0), 1.2)
    burst = [write(tmp_path, f"burst{i}.jpg", moved(soft, 10 * i)) for i in range(1, 4)]
    assert photos.pick([*burst, *good]) == good


def test_enough_photos_always_stay(tmp_path):
    good = [write(tmp_path, f"good{i}.jpg", picture(i)) for i in range(3)]
    again = write(tmp_path, "again.jpg", moved(picture(0)))
    bad = [write(tmp_path, f"bad{i}.jpg", shaken(picture(30 + i), 25 + 20 * i)) for i in range(4)]
    kept = photos.pick([*bad, again, *good])
    assert len(kept) == photos.MIN_KEEP
    assert set(kept) > {*good, again}  # repeated before blurred


def test_few_photos_are_all_kept(tmp_path):
    media = [write(tmp_path, f"{i}.jpg", shaken(picture(i))) for i in range(photos.MIN_KEEP)]
    assert photos.pick(media) == media


def test_unreadable_photo_is_kept(tmp_path):
    broken = tmp_path / "broken.jpg"
    broken.write_bytes(b"\xff\xd8 nope")
    empty = tmp_path / "empty.jpg"
    empty.write_bytes(b"")
    media = [broken, empty, *(write(tmp_path, f"{i}.jpg", picture(i)) for i in range(5))]
    assert photos.pick(media) == media


def test_can_be_turned_off(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFBEAT_PHOTOS", "0")
    media = [write(tmp_path, f"{i}.jpg", shaken(picture(1))) for i in range(7)]
    assert photos.pick(media) == media


def test_job_renders_only_the_good_photos(tmp_path, monkeypatch):
    from offbeat_api import pipeline

    seen = []

    def render(analysis, audio, media, out_dir, tick, tags, poster, subtitles):
        seen.extend(m.name for m in media)
        return fake_render(analysis, audio, media, out_dir, tick, tags)

    monkeypatch.setenv("OFFBEAT_FACES", "0")
    monkeypatch.setattr(pipeline, "analyze_track", fake_analyze)
    monkeypatch.setattr(pipeline, "render_clips", render)
    images = [shaken(picture(9)), *(picture(i) for i in range(6))]
    files = [("audio", ("t.mp3", b"ID3fake", "audio/mpeg"))]
    files += [
        ("media", (f"{i}.jpg", cv2.imencode(".jpg", im)[1].tobytes(), "image/jpeg"))
        for i, im in enumerate(images)
    ]
    client = make_client(monkeypatch, tmp_path)
    body = wait_done(client, upload(client, files).json()["id"])
    assert body["status"] == "done"
    assert seen == [f"media_{i:02d}.jpg" for i in range(2, 8)]
