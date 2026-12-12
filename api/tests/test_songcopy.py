"""Fallback copy built from the analysis."""

import re

import pytest
from offbeat_api import songcopy

TEMPLATES = ["pov_lyrics", "photo_dump", "drop_transition", "karaoke", "behind_the_scenes"]
EN = [
    "Lights go down when the bass hits hard",
    "Running off beat in the boulevard",
    "I keep on calling but you never know",
    "Every little heartbeat wants to go",
]
RO = [
    "Și mă duc pe deal când nu mai pot",
    "Doar cu tine știu că am de tot",
    "Unde ești când noaptea vine iar",
    "Îmi aduc aminte fără de habar",
]


def song(lines, drops=(34.0,)):
    """40 s: a quiet verse, then a loud chorus from 20 s; one line every 5 s."""
    return {
        "duration_sec": 40.0,
        "sections": [
            {"label": "verse", "start": 0, "end": 20},
            {"label": "chorus", "start": 20, "end": 40},
        ],
        "drops": list(drops),
        "lyrics": [{"start": 5.0 * i, "end": 5.0 * i + 4, "text": t} for i, t in enumerate(lines)],
        "energy_per_sec": [
            {"sec": s, "energy": 0.2 if s < 20 else 0.9, "mood": "chill" if s < 20 else "explosive"}
            for s in range(40)
        ],
    }


def clips(*templates):
    return [{"id": f"c{i:02d}", "template": t} for i, t in enumerate(templates, start=1)]


def write(analysis, items, windows=None, title="Late Night"):
    return songcopy.song_copy(items, analysis, windows or {}, title, ["#nova"])


def caption(analysis, template, window, **kwargs):
    copy = write(analysis, clips(template), {"c01": window}, **kwargs)
    return copy["clips"]["c01"]["caption"]


@pytest.mark.parametrize("lines", [EN, RO, []])
@pytest.mark.parametrize("known", [True, False])
@pytest.mark.parametrize("count", [1, 10, 30])
def test_every_clip_has_its_own_caption(lines, known, count):
    items = clips(*(TEMPLATES[i % 5] for i in range(count)))
    windows = {c["id"]: (i % 4 * 7.0, i % 4 * 7.0 + 12) for i, c in enumerate(items)}
    copy = write(song(lines), items, windows if known else None)
    texts = [c["caption"] for c in copy["clips"].values()]
    assert len(set(texts)) == count
    assert not any(re.search(r"[{}]|None", t) for t in texts)


def test_same_template_over_and_over_still_differs():
    copy = write(song(EN), clips(*["behind_the_scenes"] * 20))
    assert len({c["caption"] for c in copy["clips"].values()}) == 20


def test_quotes_a_line_heard_in_the_clip():
    assert EN[2] in caption(song(EN), "pov_lyrics", (9.0, 16.0))
    # the first line is only half inside, so the second one is quoted
    assert EN[1] in caption(song(EN), "pov_lyrics", (2.5, 12.0))


def test_drop_time_is_counted_from_the_clip_start():
    assert caption(song(EN), "drop_transition", (26.0, 38.0)) == "Wait for 0:08."


@pytest.mark.parametrize("window", [(0.0, 12.0), (33.0, 40.0)])
def test_no_drop_time_without_a_drop_to_wait_for(window):
    assert not re.search(r"\d:\d\d", caption(song(EN), "drop_transition", window))


def test_captions_follow_the_language_of_the_song():
    assert songcopy.language(song(RO)) == "ro"
    assert songcopy.language(song(EN)) == "en"
    assert songcopy.language(song([])) == "en"
    plain = song(["Si ma duc cand nu mai pot", "Doar cu tine si fara ea"])  # no diacritics
    assert songcopy.language(plain) == "ro"
    assert caption(song(RO), "drop_transition", (26.0, 38.0)) == "Așteaptă secunda 0:08."
    assert caption(song(RO), "karaoke", (0.0, 8.0)) == f"E rândul tău: „{RO[0]}”"


@pytest.mark.parametrize(
    "line", ["La la la la la", "Oh yeah", "This is some shit that I say", "word " * 14]
)
def test_lines_that_do_not_belong_in_a_caption_are_not_quoted(line):
    assert songcopy.quotable(line) is None


@pytest.mark.parametrize("line", ["Back to the future tonight", "Round the curves we go"])
def test_innocent_words_are_quoted(line):
    assert songcopy.quotable(line) == line


def test_does_not_promise_words_on_screen_without_lyrics():
    texts = [c["caption"] for c in write(song([]), clips(*["karaoke"] * 5))["clips"].values()]
    assert not any("on screen" in t for t in texts)


def test_hashtags_follow_drop_mood_and_language():
    loud = write(song(EN), clips("drop_transition"), {"c01": (26.0, 38.0)})["clips"]["c01"]
    assert loud["hashtags"] == ["#newmusic", "#fyp", "#beatdrop", "#turnitup", "#nova"]
    calm = write(song(RO), clips("drop_transition"), {"c01": (0.0, 12.0)})["clips"]["c01"]
    assert "#transition" in calm["hashtags"] and "#chillmusic" in calm["hashtags"]
    assert "#muzicaromaneasca" in calm["hashtags"]


def test_calendar_opens_strong_and_keeps_look_alikes_apart():
    items = clips(*TEMPLATES, *TEMPLATES)
    windows = {c["id"]: (0.0, 12.0) for c in items}
    windows["c08"] = (26.0, 38.0)  # chorus with the drop
    plan = write(song(EN), items, windows)["calendar"]
    assert plan[0]["clip_id"] == "c08" and plan[0]["day"] == 1
    assert plan[-1]["day"] == 14
    assert sorted(e["clip_id"] for e in plan) == [c["id"] for c in items]
    kind = {c["id"]: c["template"] for c in items}
    order = [kind[e["clip_id"]] for e in plan]
    assert all(a != b for a, b in zip(order, order[1:], strict=False))


def test_calendar_does_not_leave_one_template_for_the_end():
    items = clips(*TEMPLATES, *TEMPLATES[:3], *["behind_the_scenes"] * 2)
    windows = {c["id"]: (i * 2.0, i * 2.0 + 12) for i, c in enumerate(items)}
    kind = {c["id"]: c["template"] for c in items}
    order = [kind[e["clip_id"]] for e in write(song(EN), items, windows)["calendar"]]
    assert all(a != b for a, b in zip(order, order[1:], strict=False))


def test_calendar_with_many_clips_stays_within_two_weeks():
    plan = write(song(EN), clips(*TEMPLATES * 5))["calendar"]
    assert {e["day"] for e in plan} == set(range(1, 15))
    slots = [(e["day"], e["best_time"]) for e in plan]
    assert len(set(slots)) == len(slots)
