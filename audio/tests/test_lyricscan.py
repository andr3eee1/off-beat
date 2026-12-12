import json

import pytest
from offbeat_audio import lyricscan
from offbeat_audio.lyricscan import normalize, scan_lyrics, split_exclusions


def line(start, end, text):
    return {"start": start, "end": end, "text": text}


def cats(hits):
    return [(h["category"], h["word"]) for h in hits]


def test_english_hits_with_time_inside_the_line():
    hits = scan_lyrics([line(10.0, 14.0, "Pour another beer and call me drunk tonight")])
    assert cats(hits) == [("alcohol", "beer"), ("alcohol", "drunk")]
    assert all(10.0 <= h["at_sec"] <= 14.0 for h in hits)
    assert hits[0]["at_sec"] < hits[1]["at_sec"]
    assert hits[0]["line"] == "Pour another beer and call me drunk tonight"


def test_romanian_with_and_without_diacritics():
    lyrics = [
        line(1.0, 3.0, "Ne-am pus țuică în pahar"),
        line(3.0, 5.0, "Si tuica, si sampanie"),
        line(5.0, 7.0, "Fără droguri, doar noi"),
    ]
    hits = scan_lyrics(lyrics)
    assert cats(hits) == [
        ("alcohol", "țuică"),
        ("alcohol", "pahar"),
        ("alcohol", "tuica"),
        ("alcohol", "sampanie"),
        ("drugs", "droguri"),
    ]


def test_real_whisper_lines():
    # Lines Whisper wrote for real songs in storage/.
    hits = scan_lyrics(
        [
            line(0, 2, "îl bău fi tot, îl bău fi tot,"),
            line(2, 4, "O ceafă, un zugur, un pal cu vin"),
            line(4, 6, "Vin o să vezi cât te livezi"),
            line(6, 8, "Îmi vine să plec, îmi vine să plâng,"),
        ]
    )
    assert cats(hits) == [("alcohol", "bău"), ("alcohol", "bău"), ("alcohol", "cu vin")]


def test_explicit_language_both_languages():
    hits = scan_lyrics([line(0, 2, "Fuck it, ce căcat"), line(2, 4, "Motherfucker")])
    assert [h["category"] for h in hits] == ["explicit"] * 3


def test_clean_track_has_no_hits():
    lyrics = [
        line(0, 3, "Friends at the beach at sunset"),
        line(3, 6, "Vin acasă, vin la tine"),  # "vin" = I come, not wine
        line(6, 9, "Our future draws a curve over the sea"),
        line(9, 12, "Iarba verde, the beat goes on, one more shot of the camera"),
    ]
    assert scan_lyrics(lyrics) == []


def test_whole_words_only():
    assert scan_lyrics([line(0, 1, "the rumor of a ginger begin")]) == []


def test_custom_words_and_phrases():
    lyrics = [line(0, 4, "Salt on the Seaside, sea  salt on our skin")]
    hits = scan_lyrics(lyrics, words=["sea salt", "sea*"], categories=[])
    assert [(h["category"], h["word"]) for h in hits] == [
        ("custom", "Seaside"),
        ("custom", "sea  salt"),
    ]


def test_categories_can_be_narrowed():
    lyrics = [line(0, 2, "beer and weed")]
    assert cats(scan_lyrics(lyrics, categories=["drugs"])) == [("drugs", "weed")]
    with pytest.raises(ValueError):
        scan_lyrics(lyrics, categories=["violence"])


def test_hits_sorted_by_time_and_one_hit_per_word():
    lyrics = [line(20, 22, "wine"), line(5, 6, "beer")]
    hits = scan_lyrics(lyrics, words=["beer"])
    assert [h["word"] for h in hits] == ["beer", "wine"]
    assert hits[0]["category"] == "alcohol"


def test_empty_and_odd_lines():
    assert scan_lyrics([]) == []
    assert scan_lyrics([line(1, 1, ""), {"start": 3, "end": 2, "text": "beer"}]) == [
        {"category": "alcohol", "word": "beer", "line": "beer", "at_sec": 3.0}
    ]


def test_overlapping_custom_word_is_not_a_second_hit():
    hits = scan_lyrics([line(0, 2, "un pahar  cu  vin")], words=["vin", "pahar"])
    assert cats(hits) == [("alcohol", "pahar"), ("alcohol", "cu  vin")]


def test_wordy_exclusions_map_to_categories():
    assert split_exclusions(["nothing about alcohol or drugs", "no drug references"]) == (
        ["alcohol", "drugs"],
        [],
    )


def test_split_exclusions():
    assert split_exclusions(["Alcohol", "droguri", "sea salt", "Alcool", " ", "Sea  Salt"]) == (
        ["alcohol", "drugs"],
        ["sea salt"],
    )


def test_normalize_keeps_length():
    for text in ["Țuică ŞI ţară", "Mi-aduc aminte", "İstanbul"]:
        assert len(normalize(text)) == len(text)
    assert normalize("ȚUICĂ") == "tuica"


def test_cli(tmp_path, capsys):
    path = tmp_path / "a.json"
    path.write_text(
        json.dumps({"lyrics": [line(0, 2, "o bere rece"), line(2, 4, "sea salt")]}),
        encoding="utf-8",
    )
    assert lyricscan.main([str(path)]) == 0
    assert [h["word"] for h in json.loads(capsys.readouterr().out)] == ["bere"]

    assert lyricscan.main([str(path), "--exclude", "drugs", "--exclude", "sea salt"]) == 0
    assert [h["word"] for h in json.loads(capsys.readouterr().out)] == ["sea salt"]
