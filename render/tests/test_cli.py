import json
import subprocess
from pathlib import Path

from conftest import ff, frame_rgb, needs_ffmpeg, probe
from offbeat_render.__main__ import main


@needs_ffmpeg
def test_batch_renders_ten_clips_with_member_views(assets, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("OFFBEAT_SYNC", "0")
    argv = [str(assets / f) for f in ("analysis.json", "track.wav", "photo.png", "wide.mp4")]
    code = main(
        [
            *argv,
            "-o",
            str(tmp_path / "out"),
            "--batch",
            "--media-tags",
            str(assets / "tags.json"),
            "--workers",
            "4",
        ]
    )
    assert code == 0
    result = json.loads(capsys.readouterr().out)
    assert result["rendered"] >= 10 and result["failed"] == 0
    for clip in result["clips"]:
        assert probe(Path(clip["path"]))["height"] == 1920
        assert {"name", "template", "start", "end", "duration_sec"} <= set(clip)


@needs_ffmpeg
def test_one_clip_of_a_template(assets, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("OFFBEAT_SYNC", "0")
    argv = [str(assets / f) for f in ("analysis.json", "track.wav", "photo.png")]
    out = tmp_path / "one.mp4"
    assert main([*argv, "-o", str(out), "--template", "behind_the_scenes", "--caption", "hi"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["path"] == str(out) and result["captions"][0]["text"] == "hi"


def _frame(path: Path, n: int) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"select=eq(n\\,{n}),scale=54:96"]
        + ["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True,
        check=True,
    ).stdout


@needs_ffmpeg
def test_photo_dump_of_only_video_holds_still_frames(assets, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("OFFBEAT_SYNC", "0")
    moving = tmp_path / "moving.mp4"
    ff("-f", "lavfi", "-i", "testsrc=s=270x480:r=25:d=40", str(moving))
    out = tmp_path / "dump.mp4"
    argv = [str(assets / "analysis.json"), str(assets / "track.wav"), str(moving)]
    assert main([*argv, "-o", str(out), "--template", "photo_dump"]) == 0
    result = json.loads(capsys.readouterr().out)
    first = round(result["cuts"][1] * 30) - round(result["cuts"][0] * 30)
    a, b = _frame(out, 1), _frame(out, first - 2)
    diff = sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a)
    assert diff < 2  # the same picture all segment long


def _magenta(path: Path, n: int) -> bool:
    r, g, b = frame_rgb(path, n)
    return r > 200 and g < 60 and b > 200


@needs_ffmpeg
def test_with_a_poster_every_clip_ends_on_it(assets, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("OFFBEAT_SYNC", "0")
    poster = tmp_path / "poster.png"
    ff("-f", "lavfi", "-i", "color=c=magenta:s=1000x1000", "-frames:v", "1", str(poster))
    argv = [str(assets / f) for f in ("analysis.json", "track.wav", "photo.png", "wide.mp4")]
    assert main([*argv, "-o", str(tmp_path / "out"), "--batch", "--poster", str(poster)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["rendered"] >= 10 and result["failed"] == 0
    for clip in result["clips"]:
        path = Path(clip["path"])
        first = round((clip["poster_start"] - clip["start"]) * 30)
        last = probe(path)["frames"] - 1
        assert 1.5 <= clip["end"] - clip["poster_start"] <= 2.5
        assert clip["poster_start"] in clip["cuts"]

        assert _magenta(path, first + 1) and _magenta(path, last)  # nothing drawn over it
        assert not _magenta(path, first - 2) and not _magenta(path, 0)


@needs_ffmpeg
def test_a_real_job_with_member_views_and_photos_ends_on_the_poster(
    assets, tmp_path, capsys, monkeypatch
):
    # what the API sends: whole videos with member views in the tags, photos, the poster
    monkeypatch.setenv("OFFBEAT_SYNC", "0")
    poster = tmp_path / "poster.png"
    ff("-f", "lavfi", "-i", "color=c=magenta:s=1000x1400", "-frames:v", "1", str(poster))
    argv = [str(assets / f) for f in ("analysis.json", "track.wav", "photo.png", "wide.mp4")]
    argv += ["--media-tags", str(assets / "tags.json"), "--poster", str(poster)]
    assert main([*argv, "-o", str(tmp_path / "out"), "--batch"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["poster"] == str(poster)
    assert result["ending_on_poster"] == result["rendered"] >= 10
    for clip in result["clips"]:
        path = Path(clip["path"])
        last = probe(path)["frames"] - 1
        assert _magenta(path, last) and _magenta(path, last - 30)


def test_no_subtitles_plans_the_job_without_lyrics(assets, tmp_path, monkeypatch):
    import offbeat_render.__main__ as cli

    seen = {}

    def fake_batch(analysis, *args, **kwargs):
        seen["analysis"] = analysis
        return {"clips": [], "rendered": 0, "failed": 0, "render_sec": 0.0}

    monkeypatch.setattr(cli, "render_batch", fake_batch)
    argv = [str(assets / f) for f in ("analysis.json", "track.wav", "photo.png")]
    lyrics = json.loads((assets / "analysis.json").read_text()).get("lyrics")
    assert main([*argv, "-o", str(tmp_path), "--batch"]) == 0
    assert seen["analysis"].get("lyrics") == lyrics
    assert main([*argv, "-o", str(tmp_path), "--batch", "--no-subtitles"]) == 0
    assert seen["analysis"]["lyrics"] == []
