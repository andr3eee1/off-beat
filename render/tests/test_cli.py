import json
from pathlib import Path

from conftest import needs_ffmpeg, probe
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
