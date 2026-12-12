from pathlib import Path

import pytest
from offbeat_render import batch, text
from offbeat_render.batch import ClipJob, render_job
from offbeat_render.text import FONTFILE_ENV, default_fontfile, drawtext_line


def test_default_fontfile_uses_fontconfig_off_windows():
    assert default_fontfile("linux", env={}) is None
    assert default_fontfile("darwin", env={}) is None


def test_default_fontfile_env_wins_everywhere(tmp_path):
    font = tmp_path / "mine.ttf"
    assert default_fontfile("linux", env={FONTFILE_ENV: str(font)}) == font
    assert default_fontfile("win32", env={FONTFILE_ENV: str(font)}) == font


def test_default_fontfile_on_windows_picks_first_existing_system_font(tmp_path):
    fonts = tmp_path / "Fonts"
    fonts.mkdir()
    (fonts / "segoeuib.ttf").write_bytes(b"")
    (fonts / "verdanab.ttf").write_bytes(b"")
    assert default_fontfile("win32", env={"WINDIR": str(tmp_path)}) == fonts / "segoeuib.ttf"
    (fonts / "arialbd.ttf").write_bytes(b"")
    assert default_fontfile("win32", env={"WINDIR": str(tmp_path)}) == fonts / "arialbd.ttf"


def test_default_fontfile_on_windows_without_fonts_says_what_to_set(tmp_path):
    with pytest.raises(RuntimeError, match=FONTFILE_ENV):
        default_fontfile("win32", env={"WINDIR": str(tmp_path)})


def test_drawtext_line_uses_default_fontfile_with_forward_slashes(tmp_path, monkeypatch):
    monkeypatch.setattr(text, "default_fontfile", lambda: Path("C:/Windows/Fonts/arialbd.ttf"))
    f = drawtext_line("hi", tmp_path / "a.txt", 10, 40)
    assert "fontfile='C\\:/Windows/Fonts/arialbd.ttf'" in f
    assert "font=" not in f.replace("fontfile=", "")


def test_drawtext_line_without_fontfile_off_windows_uses_font_name(tmp_path, monkeypatch):
    monkeypatch.setattr(text, "default_fontfile", lambda: None)
    f = drawtext_line("hi", tmp_path / "a.txt", 10, 40)
    assert "font='Sans\\:style=Bold'" in f
    assert "fontfile=" not in f


@pytest.mark.parametrize(
    ("template", "takes_font"),
    [
        ("pov_lyrics", True),
        ("karaoke", True),
        ("behind_the_scenes", True),
        ("photo_dump", False),
        ("drop_transition", False),
    ],
)
def test_render_job_passes_fontfile_to_text_templates(template, takes_font, monkeypatch):
    seen = {}

    def fake_render(*args, **kwargs):
        seen.update(kwargs)
        return {}

    monkeypatch.setattr(batch.TEMPLATES[template], "render", fake_render)
    font = Path("font.ttf")
    render_job(ClipJob("x", template), {}, Path("a.mp3"), [], Path("x.mp4"), 2, font)
    assert seen.get("fontfile") == (font if takes_font else None)
    assert seen["threads"] == 2
