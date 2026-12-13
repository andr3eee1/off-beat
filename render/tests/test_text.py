from pathlib import Path

import pytest
from offbeat_render import text
from offbeat_render.text import FONTFILE_ENV, default_fontfile, drawtext_line


def test_default_fontfile_is_the_bundled_font_then_fontconfig(monkeypatch, tmp_path):
    assert default_fontfile("linux", env={}) == text.FONT_FILE
    assert text.FONT_FILE.is_file() and (text.FONT_FILE.parent / "OFL.txt").is_file()
    monkeypatch.setattr(text, "FONT_FILE", tmp_path / "missing.ttf")
    assert default_fontfile("linux", env={}) is None
    assert default_fontfile("darwin", env={}) is None


def test_default_fontfile_env_wins_everywhere(tmp_path):
    font = tmp_path / "mine.ttf"
    assert default_fontfile("linux", env={FONTFILE_ENV: str(font)}) == font
    assert default_fontfile("win32", env={FONTFILE_ENV: str(font)}) == font


def test_default_fontfile_on_windows_picks_first_existing_system_font(tmp_path, monkeypatch):
    monkeypatch.setattr(text, "FONT_FILE", tmp_path / "missing.ttf")
    fonts = tmp_path / "Fonts"
    fonts.mkdir()
    (fonts / "segoeuib.ttf").write_bytes(b"")
    (fonts / "verdanab.ttf").write_bytes(b"")
    assert default_fontfile("win32", env={"WINDIR": str(tmp_path)}) == fonts / "segoeuib.ttf"
    (fonts / "arialbd.ttf").write_bytes(b"")
    assert default_fontfile("win32", env={"WINDIR": str(tmp_path)}) == fonts / "arialbd.ttf"


def test_default_fontfile_on_windows_without_fonts_says_what_to_set(tmp_path, monkeypatch):
    monkeypatch.setattr(text, "FONT_FILE", tmp_path / "missing.ttf")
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


def test_lyric_cues_trim_overlapping_lines():
    from offbeat_render.timeline import ClipPlan

    clip = ClipPlan([10.0, 12.0, 14.0])
    lyrics = [
        {"start": 10.5, "end": 12.5, "text": "first"},
        {"start": 12.0, "end": 13.0, "text": " second   line "},
        {"start": 20.0, "end": 21.0, "text": "outside"},
    ]
    cues = text.lyric_cues(lyrics, clip)
    assert [(c.first, c.last, c.text) for c in cues] == [(15, 59, "first"), (60, 89, "second line")]


def test_text_has_an_outline_and_shadow_and_no_box(tmp_path):
    f = drawtext_line("hi", tmp_path / "a.txt", 10, 72)
    assert "box=" not in f and "borderw=6" in f and "shadowy=4" in f


def test_text_blocks_stay_in_the_lower_safe_area():
    from offbeat_render.timeline import HEIGHT

    for n in (1, 2, 3, 4):
        top = text.block_top(n, text.LOWER, 76)
        bottom = top + n * text.line_step(76)
        assert top > HEIGHT * 0.5 and bottom <= round(HEIGHT * text.SAFE_BOTTOM)


def test_wrapping_keeps_hyphenated_words_whole(tmp_path):
    filters = text.drawtext_block("Țin minte tot ce-ai spus", tmp_path, "l", 0.7, 76, wrap=18)
    rows = sorted(tmp_path.glob("l_*.txt"))
    assert len(filters) == 2 and rows[1].read_text(encoding="utf-8") == "ce-ai spus"
