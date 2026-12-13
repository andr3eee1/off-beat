"""Framing the uploads of a job, next to the audio analysis."""

import json
import time
from pathlib import Path

import cv2
import jsonschema
import numpy as np
import pytest
from offbeat_api import faces, framing, mock, views
from offbeat_api.faces import Face, Shot, Upload
from red import RedFinder, picture

TAGS_SCHEMA = json.loads(
    (mock.REPO_ROOT / "contracts" / "media_tags.schema.json").read_text(encoding="utf-8")
)
SIDE = Upload(1920, 1080, [Shot(i * 0.25, [Face(0.9, 0.5, 0.1, 0.1)]) for i in range(20)])


def write(path, image):
    cv2.imencode(path.suffix, image)[1].tofile(path)
    return path


def a_view(name, *seen):
    return views.View(name, list(seen), np.zeros(1), np.zeros(1), np.zeros(1))


def test_photos_are_cropped_around_the_face(tmp_path):
    side = write(tmp_path / "side.png", picture(560))
    middle = write(tmp_path / "middle.jpg", picture(290))
    empty = write(tmp_path / "empty.jpg", picture(None))
    broken = tmp_path / "broken.jpg"
    broken.write_bytes(b"\xff\xd8nope")
    media = [side, middle, empty, broken]

    result = framing.frame_media(media, tmp_path / "framed", RedFinder)
    assert result[1:] == media[1:]
    assert result[0] != side
    framed = faces.read_image(result[0])
    assert framed.shape == (faces.HEIGHT, faces.WIDTH, 3)
    found = RedFinder().faces(framed)[0]
    assert found.x + found.w / 2 < 0.95


@pytest.mark.parametrize("size", [(1600, 900), (900, 1200), (500, 1500)])
def test_a_photo_of_the_audience_is_shown_whole(tmp_path, monkeypatch, size):
    width, height = size
    image = np.full((height, width, 3), 90, np.uint8)
    image[:, : width // 10] = image[:, -(width // 10) :] = (0, 0, 255)  # the far sides
    path = write(tmp_path / "fans.png", image)
    monkeypatch.setattr(faces, "audience", lambda *_: True)

    found = framing.Found()
    [out] = framing.frame_media([path], tmp_path / "framed", RedFinder, found=found)
    assert found.subjects == {0: "other"}
    framed = faces.read_image(out)
    assert framed.shape == (faces.HEIGHT, faces.WIDTH, 3)
    middle = framed[faces.HEIGHT // 2].astype(int)
    shown = min(faces.WIDTH, round(width * faces.HEIGHT / height))
    for x in (faces.WIDTH // 2 - shown // 2 + 10, faces.WIDTH // 2 + shown // 2 - 10):
        assert middle[x][2] > 200 and middle[x][0] < 50


def test_tags_name_the_uploads_and_their_views(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFBEAT_FACES", "0")
    media = [tmp_path / "a.mp4", tmp_path / "b.mov", tmp_path / "c.png", tmp_path / "d.mp4"]
    framed = framing.start(media, tmp_path)
    assert framed.tags(media, tmp_path) == {"media": {}}

    framed.found.subjects = {0: "artist", 1: "other", 2: "artist"}
    files = [tmp_path / "framed" / "views" / f"a.{n}.mp4" for n in ("singer", "member_2")]
    plans = [a_view("singer", (0.0, 4.5), (6.0, 9.0)), a_view("member_2", (2.0, 9.0))]
    framed.found.views = {0: list(zip(plans, files, strict=True))}
    tags = framed.tags([*media[:2], Path("framed/c.jpg"), media[3]], tmp_path)
    jsonschema.validate(tags, TAGS_SCHEMA)
    assert tags["media"] == {
        "a.mp4": {
            "subject": "artist",
            "lead": "singer",
            "views": {
                "singer": {"file": "framed/views/a.singer.mp4", "seen": [[0.0, 4.5], [6.0, 9.0]]},
                "member_2": {"file": "framed/views/a.member_2.mp4", "seen": [[2.0, 9.0]]},
            },
        },
        "b.mov": {"subject": "other"},
        "c.jpg": {"subject": "artist"},
    }


def test_failure_and_off_switch_keep_the_originals(tmp_path, monkeypatch):
    media = [Path("a.jpg")]

    def boom(*_, **__):
        raise RuntimeError("boom")

    monkeypatch.setattr(framing, "frame_media", boom)
    assert framing.start(media, tmp_path).result() == media

    monkeypatch.setenv("OFFBEAT_FACES", "0")
    assert framing.start(media, tmp_path).future is None


@pytest.mark.parametrize(
    ("value", "videos", "photos"),
    [(None, 30, 30), ("", 30, 30), ("240", 240, 30), ("5", 5, 5), ("x", 30, 30), ("-1", 30, 30)],
)
def test_the_wait_is_a_setting(monkeypatch, value, videos, photos):
    monkeypatch.delenv("OFFBEAT_FRAMING_WAIT", raising=False)
    if value is not None:
        monkeypatch.setenv("OFFBEAT_FRAMING_WAIT", value)
    assert framing.wait_setting([Path("a.jpg"), Path("b.mp4")]) == videos
    assert framing.wait_setting([Path("a.jpg"), Path("b.png")]) == photos


def test_timeout_before_the_faces_are_found(tmp_path, monkeypatch, caplog):
    def scan(path, finder, stop):
        assert stop.wait(5)
        raise faces.Stopped

    monkeypatch.setattr(faces, "Finder", RedFinder)
    monkeypatch.setattr(faces, "scan", scan)
    assert framing.start([Path("a.mp4")], tmp_path).result(wait=0.2) == [Path("a.mp4")]
    assert "1 videos not searched for faces yet" in caplog.text


def test_timeout_keeps_what_is_ready_and_starts_nothing_new(tmp_path, monkeypatch, caplog):
    media = [Path("slow.mp4"), Path("later.mp4"), Path("quick.jpg")]
    begun = []

    def write_views(path, plans, out_dir, width, height, stop):
        begun.append(path.name)
        assert stop.wait(5)
        raise faces.Stopped

    monkeypatch.setattr(framing, "WORKERS", 1)
    monkeypatch.setattr(faces, "Finder", RedFinder)
    monkeypatch.setattr(faces, "scan", lambda *_: SIDE)
    monkeypatch.setattr(faces, "crop_photo", lambda *_: Path("framed.jpg"))
    monkeypatch.setattr(views, "write", write_views)
    framed = framing.start(media, tmp_path)
    began = time.monotonic()
    ready = framed.result(wait=0.3)
    assert ready == [media[0], media[1], Path("framed.jpg")]
    framed.future.result()
    assert time.monotonic() - began < 2
    assert begun == ["slow.mp4"]
    [line] = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert "member close-ups skipped: framing stopped after 0.3 s (2 views unfinished)" in line
    assert all("views" not in entry for entry in framed.tags(ready, tmp_path)["media"].values())


def test_timeout_keeps_the_views_written_first(tmp_path, monkeypatch, caplog):
    """The lead and one more are ready when the time runs out in the middle of the rest."""

    def write_views(path, plans, out_dir, width, height, stop):
        if plans[0].name != "singer":
            assert stop.wait(5)
            raise faces.Stopped
        return [out_dir / f"{v.name}.mp4" for v in plans]

    names = ["singer", "member_2", "member_3", "member_4"]
    plans = [views.View(n, [(0.0, 1.0)], np.zeros(1), np.zeros(1), np.zeros(1)) for n in names]
    monkeypatch.setattr(faces, "Finder", RedFinder)
    monkeypatch.setattr(faces, "scan", lambda *_: SIDE)
    monkeypatch.setattr(views, "plan", lambda *_: plans)
    monkeypatch.setattr(views, "write", write_views)
    media = [Path("band.mp4")]
    framed = framing.start(media, tmp_path)
    framed.result(wait=0.5)
    entry = framed.tags(media, tmp_path)["media"]["band.mp4"]
    assert entry["lead"] == "singer"
    assert list(entry["views"]) == ["singer", "member_2"]
    assert "2 views unfinished" in caplog.text
