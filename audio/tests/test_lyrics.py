import json
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from offbeat_audio import lyrics
from offbeat_audio.analyze import SR, analyze
from offbeat_audio.lyrics import (
    Word,
    clean_words,
    extract_lyrics,
    group_lines,
    is_hallucinated_segment,
)

SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts/audio_analysis.schema.json").read_text()
)


def words_from(spec: list[tuple[float, float, str]]) -> list[Word]:
    return [Word(s, e, t) for s, e, t in spec]


def test_long_pause_starts_new_line():
    words = words_from(
        [
            (1.0, 1.3, " Hold"),
            (1.3, 1.6, " me"),
            (1.6, 2.0, " close"),
            (3.0, 3.3, " Never"),
            (3.3, 3.6, " let"),
            (3.6, 3.9, " go"),
        ]
    )
    assert group_lines(words) == [
        {"start": 1.0, "end": 2.0, "text": "Hold me close"},
        {"start": 3.0, "end": 3.9, "text": "Never let go"},
    ]


def test_short_pause_keeps_short_line_together():
    words = words_from([(0.0, 0.3, "I"), (0.6, 0.9, "know"), (1.2, 1.5, "you")])
    assert [ln["text"] for ln in group_lines(words)] == ["I know you"]


def test_long_line_is_split():
    words = [Word(i * 0.3, i * 0.3 + 0.25, f"w{i}") for i in range(25)]
    lines = group_lines(words)
    assert len(lines) >= 3
    assert all(len(ln["text"].split()) <= lyrics.MAX_LINE_WORDS for ln in lines)
    assert all(ln["end"] - ln["start"] <= lyrics.MAX_LINE_SEC for ln in lines)


def test_segment_start_breaks_line():
    words = words_from([(0.0, 0.3, "one"), (0.3, 0.6, "two"), (0.7, 1.0, "three")])
    lines = group_lines(words, segment_starts={0.7})
    assert [ln["text"] for ln in lines] == ["one two", "three"]


def test_punctuation_is_attached():
    words = words_from([(0.0, 0.3, "Hey"), (0.3, 0.4, " ,"), (0.4, 0.7, "you"), (0.7, 0.8, "!")])
    assert group_lines(words)[0]["text"] == "Hey, you!"


def test_clean_words_caps_stretched_word_and_drops_noise():
    words = [
        Word(1.0, 9.0, " love", 0.9),
        Word(9.5, 9.8, " ", 0.9),
        Word(10.0, 10.3, "...", 0.9),
        Word(10.5, 10.8, "mumble", 0.05),
        Word(11.0, 11.3, "yeah", 0.9),
    ]
    out = clean_words(words)
    assert [w.text for w in out] == ["love", "yeah"]
    assert out[0].end == pytest.approx(1.0 + lyrics.MAX_WORD_SEC)


def test_boilerplate_hallucination_dropped():
    words = words_from([(0.0, 0.3, "Thanks"), (0.3, 0.5, "for"), (0.5, 0.9, "watching")])
    assert group_lines(words) == []


def test_hallucinated_segment_signals():
    assert is_hallucinated_segment(0.1, 7.0, -0.2)  # repetition loop
    assert is_hallucinated_segment(0.94, 1.2, -0.25)  # instrumental window
    assert is_hallucinated_segment(0.7, 1.2, -1.5)
    assert not is_hallucinated_segment(0.2, 1.6, -0.4)


def test_extract_lyrics_uses_whisper_words(monkeypatch):
    def fake(y, sr, model, language):
        return words_from([(0.5, 0.8, "la"), (0.8, 1.2, "la"), (5.0, 5.5, "end")]), {0.5}

    monkeypatch.setattr(lyrics, "transcribe_words", fake)
    y = np.full(SR * 4, 0.1, dtype=np.float32)
    # Lines past the end of the audio are dropped, ends are clamped to the duration.
    assert extract_lyrics(y, SR) == [{"start": 0.5, "end": 1.2, "text": "la la"}]


def test_extract_lyrics_survives_missing_whisper(monkeypatch, capsys):
    def boom(*args, **kwargs):
        raise ImportError("no faster_whisper")

    monkeypatch.setattr(lyrics, "transcribe_words", boom)
    assert extract_lyrics(np.full(SR, 0.1, dtype=np.float32), SR) == []
    assert "lyrics skipped" in capsys.readouterr().err


def test_silence_skips_whisper(monkeypatch):
    monkeypatch.setattr(lyrics, "transcribe_words", pytest.fail)
    assert extract_lyrics(np.zeros(SR, dtype=np.float32), SR) == []


def test_analyze_fills_lyrics(monkeypatch):
    monkeypatch.setattr(
        lyrics, "transcribe_words", lambda *a, **k: (words_from([(1.0, 1.5, "hello")]), set())
    )
    t = np.arange(SR * 5) / SR
    y = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    out = analyze(y, SR, lyrics_model="tiny")
    jsonschema.validate(out, SCHEMA)
    assert out["lyrics"] == [{"start": 1.0, "end": 1.5, "text": "hello"}]
    assert analyze(y, SR)["lyrics"] == []
