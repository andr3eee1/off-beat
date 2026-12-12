import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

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
    # Values measured with the small model on librosa example tracks.
    assert is_hallucinated_segment(0.43, 9.44, -0.16)  # "It's like a dream" loop
    assert is_hallucinated_segment(0.88, 0.27, -0.79)  # "You" over an instrumental
    assert is_hallucinated_segment(0.87, 1.08, -0.89)  # "Oh" over an instrumental
    assert is_hallucinated_segment(0.7, 1.2, -1.5)
    assert not is_hallucinated_segment(0.2, 1.6, -0.4)
    # A sung chorus: high no-speech but a confident decode. Must be kept.
    assert not is_hallucinated_segment(0.84, 1.35, -0.46)


def test_sound_tag_line_dropped_but_real_lyric_kept():
    tag = words_from([(2.2, 3.5, " Music")])
    assert group_lines(tag) == []
    assert group_lines(words_from([(0.0, 0.5, "[upbeat"), (0.5, 1.0, "music]")])) == []
    lyric = words_from(
        [(0.0, 0.3, "I"), (0.3, 0.6, "hear"), (0.6, 0.8, "the"), (0.8, 1.2, "music")]
    )
    assert [ln["text"] for ln in group_lines(lyric)] == ["I hear the music"]


def spaced(text: str, t0: float = 0.0) -> list[Word]:
    return [Word(t0 + i * 0.3, t0 + i * 0.3 + 0.25, f" {t}") for i, t in enumerate(text.split())]


@pytest.mark.parametrize(
    "text", ["Thank you.", "Thank you very much.", "We'll be right back.", "Bye!"]
)
def test_stock_phrase_line_dropped(text):
    # large-v3-turbo output on librosa instrumentals (no_speech_prob is 0.0 there).
    assert group_lines(spaced(text)) == []


def test_stock_phrase_segment_dropped_before_word_cleaning(monkeypatch):

    def seg(text, words):
        return NS(
            text=text,
            no_speech_prob=0.0,
            compression_ratio=0.6,
            avg_logprob=-0.4,
            words=[NS(start=s, end=e, word=w, probability=p) for s, e, w, p in words],
        )

    segments = [
        # "Thank" is low-confidence: word cleaning alone would leave a bare "you."
        seg(" Thank you.", [(0.7, 1.2, " Thank", 0.05), (1.2, 2.2, " you.", 0.6)]),
        seg(" Hold me close", [(3.0, 3.3, " Hold", 0.9), (3.3, 3.6, " me", 0.9)]),
    ]
    model = NS(transcribe=lambda audio, **kw: (iter(segments), None))
    monkeypatch.setattr(lyrics, "_load_model", lambda name, device: model)
    words, starts = lyrics.transcribe_words(np.zeros(16000, dtype=np.float32), 16000)
    assert [w.text for w in words] == [" Hold", " me"]
    assert starts == {3.0}


def test_stock_phrase_inside_lyric_kept():
    text = "Thank you for loving me"
    assert [ln["text"] for ln in group_lines(spaced(text))] == [text]


def test_capitalised_word_starts_new_line():
    # Whisper output on a real song: two sung lines inside one segment.
    text = "my baby, it's a beautiful day Let's call into work"
    words = [Word(i * 0.3, i * 0.3 + 0.25, f" {t}") for i, t in enumerate(text.split())]
    assert [ln["text"] for ln in group_lines(words)] == [
        "my baby, it's a beautiful day",
        "Let's call into work",
    ]


def test_i_does_not_break_line():
    text = "nothing but time I just wanna I'm here"
    words = [Word(i * 0.3, i * 0.3 + 0.25, t) for i, t in enumerate(text.split())]
    assert [ln["text"] for ln in group_lines(words)] == [text]


def test_punctuation_breaks_long_line():
    text = "I've got nothing but time on my hands, I just wanna spend a little time"
    words = [Word(i * 0.3, i * 0.3 + 0.25, t) for i, t in enumerate(text.split())]
    assert [ln["text"] for ln in group_lines(words)] == [
        "I've got nothing but time on my hands,",
        "I just wanna spend a little time",
    ]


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


# ---------- GPU / CPU choice (#75) ----------


def _segment(text, start):
    return NS(
        text=text,
        no_speech_prob=0.0,
        compression_ratio=0.6,
        avg_logprob=-0.4,
        words=[NS(start=start, end=start + 0.3, word=text, probability=0.9)],
    )


class FakeWhisper:
    """Records which devices were loaded; a device in `broken` fails like a GPU without
    the CUDA libraries: loading works, the error comes while reading the segments."""

    def __init__(self, monkeypatch, cuda_devices: int, broken: tuple[str, ...] = ()):
        self.loaded: list[str] = []
        self.broken = broken
        monkeypatch.setitem(
            sys.modules, "ctranslate2", NS(get_cuda_device_count=lambda: cuda_devices)
        )
        monkeypatch.setattr(lyrics, "_GPU_FAILED", False)
        monkeypatch.setattr(lyrics, "_load_model", self.load)

    def load(self, name, device):
        self.loaded.append(device)
        return NS(transcribe=lambda audio, **kw: (self.segments(device), None))

    def segments(self, device):
        if device in self.broken:
            raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
        yield _segment(f" on-{device}", 1.0)


def _words():
    words, _ = lyrics.transcribe_words(np.zeros(16000, dtype=np.float32), 16000)
    return [w.text for w in words]


def test_no_gpu_runs_on_cpu(monkeypatch, capsys):
    fake = FakeWhisper(monkeypatch, cuda_devices=0)
    assert _words() == [" on-cpu"]
    assert fake.loaded == ["cpu"]
    assert capsys.readouterr().err == ""


def test_gpu_without_cuda_libraries_falls_back_to_cpu(monkeypatch, capsys):
    fake = FakeWhisper(monkeypatch, cuda_devices=1, broken=("cuda",))
    assert _words() == [" on-cpu"]
    assert fake.loaded == ["cuda", "cpu"]
    err = capsys.readouterr().err
    assert "GPU failed" in err and "cublas64_12.dll" in err
    # The next track goes straight to the CPU, without another GPU attempt or warning.
    assert _words() == [" on-cpu"]
    assert fake.loaded == ["cuda", "cpu", "cpu"]
    assert capsys.readouterr().err == ""


def test_gpu_load_failure_falls_back_to_cpu(monkeypatch, capsys):
    fake = FakeWhisper(monkeypatch, cuda_devices=1)
    load = fake.load

    def load_or_fail(name, device):
        if device == "cuda":
            fake.loaded.append(device)
            raise ValueError("unsupported compute type float16")
        return load(name, device)

    monkeypatch.setattr(lyrics, "_load_model", load_or_fail)
    assert _words() == [" on-cpu"]
    assert fake.loaded == ["cuda", "cpu"]
    assert "GPU failed" in capsys.readouterr().err


def test_working_gpu_is_used(monkeypatch, capsys):
    fake = FakeWhisper(monkeypatch, cuda_devices=1)
    assert _words() == [" on-cuda"]
    assert fake.loaded == ["cuda"]
    assert capsys.readouterr().err == ""


def test_missing_whisper_is_not_retried_on_cpu(monkeypatch):
    FakeWhisper(monkeypatch, cuda_devices=1)

    def no_whisper(name, device):
        raise ImportError("no faster_whisper")

    monkeypatch.setattr(lyrics, "_load_model", no_whisper)
    with pytest.raises(ImportError):
        _words()


# ---------- Romanian boilerplate (#98) ----------

ROMANIAN_HALLUCINATIONS = [
    # Seen on a live concert video and on "Aer" (ADI x Alexandra Stan).
    "uitați să vă abonați la canal!",
    "uitați să vă abonați la revedere!",
    "MULȚUMIT PENTRU VIZIONARE",
    "Să vă mulțumim pentru vizionare!",
    "Vitor, pentru vizionare, altă centra iest vădă",
    "Muzica de intro",
    "Muzica",
    # Cedilla and no-diacritics spellings of the same phrases.
    "Mulţumim pentru vizionare",
    "nu uitati sa va abonati",
    "Abonează-te la canal",
    "Subtitrare realizată de comunitate",
    "Aplauze",
    "Mulțumesc frumos!",
    "La revedere!",
]


@pytest.mark.parametrize("text", ROMANIAN_HALLUCINATIONS)
def test_romanian_boilerplate_dropped(text):
    assert group_lines(spaced(text)) == []


@pytest.mark.parametrize(
    "text",
    [
        "Muzica A sune cu luna,",  # real lyric from "Aer"
        "Rege pe deal, seara pe bloc",
        "îi place noaptea furtună",
        "mulțumesc că ești aici cu mine",  # thanks as part of a real line
    ],
)
def test_romanian_lyrics_kept(text):
    assert [ln["text"] for ln in group_lines(spaced(text))] == [text]


def test_sung_muzica_segment_joins_its_line(monkeypatch):
    # On "Aer" Whisper put the sung "Muzica" in a segment of its own; it must not be
    # dropped as a sound tag before it joins "A sune cu luna,".
    from types import SimpleNamespace as NS

    def seg(words):
        text = "".join(w for _, _, w in words)
        return NS(
            text=text,
            no_speech_prob=0.0,
            compression_ratio=0.6,
            avg_logprob=-0.3,
            words=[NS(start=s, end=e, word=w, probability=0.9) for s, e, w in words],
        )

    segments = [
        seg([(28.4, 28.9, " Muzica")]),
        seg(
            [(29.0, 29.3, " A"), (29.3, 29.7, " sune"), (29.7, 30.0, " cu"), (30.0, 30.5, " luna,")]
        ),
    ]
    model = NS(transcribe=lambda audio, **kw: (iter(segments), None))
    monkeypatch.setattr(lyrics, "_gpu_available", lambda: False)
    monkeypatch.setattr(lyrics, "_load_model", lambda name, device: model)
    words, starts = lyrics.transcribe_words(np.zeros(16000, dtype=np.float32), 16000)
    assert [ln["text"] for ln in group_lines(clean_words(words), starts)] == [
        "Muzica A sune cu luna,"
    ]


def test_thanks_for_watching_split_over_two_lines_is_dropped(monkeypatch):
    # La galop (live): Whisper's segment "Să vă mulțumesc pentru vizionare!" has a long gap
    # before the last word, so line grouping split it into "Să vă mulțumesc pentru" and
    # "vizionare!", and neither line matched on its own (#120).
    def seg(words):
        return NS(
            text="".join(w for _, _, w in words),
            no_speech_prob=0.0,
            compression_ratio=0.9,
            avg_logprob=-0.3,
            words=[NS(start=s, end=e, word=w, probability=0.9) for s, e, w in words],
        )

    segments = [
        seg([(20.0, 20.4, " tot"), (20.4, 21.0, " rizit,")]),
        seg(
            [
                (31.9, 32.3, " Să"),
                (32.3, 32.6, " vă"),
                (32.6, 33.6, " mulțumesc"),
                (33.6, 34.6, " pentru"),
                (59.0, 59.0, " vizionare!"),
            ]
        ),
    ]
    model = NS(transcribe=lambda audio, **kw: (iter(segments), None))
    monkeypatch.setattr(lyrics, "_gpu_available", lambda: False)
    monkeypatch.setattr(lyrics, "_load_model", lambda name, device: model)
    words, starts = lyrics.transcribe_words(np.zeros(16000, dtype=np.float32), 16000)
    assert [ln["text"] for ln in group_lines(clean_words(words), starts)] == ["tot rizit,"]
