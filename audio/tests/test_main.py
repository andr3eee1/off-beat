from offbeat_audio.__main__ import summary

RESULT = {"duration_sec": 166.626, "bpm": 103.01, "beats": [0.5] * 288, "downbeats": [0.5] * 72}


def line(lyrics_on: bool, lines: int) -> str:
    return summary("track.wav", {**RESULT, "lyrics": [{}] * lines}, 22.4, lyrics=lyrics_on)


def test_lyrics_off_says_so():
    text = line(False, 0)
    assert "lyrics off (--no-lyrics)" in text
    assert "0 lyric lines" not in text


def test_lyrics_found():
    assert "18 lyric lines in 22.4s" in line(True, 18)


def test_whisper_heard_nothing():
    assert "0 lyric lines (none heard)" in line(True, 0)


def test_the_rest_of_the_line_is_unchanged():
    assert line(True, 3).startswith(
        "track.wav: 166.626s, 103.01 bpm, 288 beats, 72 downbeats, 3 lyric lines"
    )
