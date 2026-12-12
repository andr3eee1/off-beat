"""Captions, hashtags and a calendar built from the audio analysis, without an LLM.

Used when there is no API key, the call fails, or the model skips a clip. Each
caption is a template filled with what is known about its clip: a lyric sung in
it, the second the drop lands, the section, the mood. Templates only say things
that are true for any artist: nothing about release dates, tours or how the
footage was made. Romanian songs get Romanian captions, all others English.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

# Words that are common in one language and rare in the other.
RO_WORDS = set(
    "și si în sa să nu că ca pe din cu mă ma te îmi imi mi-e sunt ești este mai doar când cand"
    " unde tu eu noi ea lui mea meu ta tău tau asta dar fără fara tot toate ce cum un".split()
)
EN_WORDS = set(
    "the and you i i'm to my me we it's it is of in on your that don't all when this for be are"
    " with no so what up down just like got a".split()
)

# A line with one of these is not quoted; the song itself is the artist's business.
RUDE = re.compile(
    r"\b(fuck\w*|motherfuck\w*|shit\w*|bitch\w*|nigg\w*|pussy|dick|cunt|whore"
    r"|pul[aăeiî]\w*|pizd\w*|fut(e|em|ut\w*|ai)?|muie|curv(a|ă|ele|elor)|căca\w*|cacat\w*)\b",
    re.IGNORECASE,
)

# What a template needs: {line} a lyric, {at} a drop time, {title} nothing (there is
# always a name for the track). "words" needs lyrics on screen, "chorus", "calm" and
# "loud" need that section or mood.
TEMPLATES = {
    "en": {
        "pov_lyrics": [
            ("", "“{line}” Who does this line remind you of?"),
            ("", "The line I keep coming back to: “{line}”"),
            ("", "POV: {title} is stuck in your head."),
            ("", "POV: you just found your next song on repeat."),
        ],
        "drop_transition": [
            ("", "Wait for {at}."),
            ("", "Sound on. It hits at {at}."),
            ("", "Sound on for this part of {title}."),
            ("", "Volume up before you press play."),
        ],
        "karaoke": [
            ("", "Your turn: “{line}”"),
            ("", "Sing this one with me: “{line}”"),
            ("words", "The words are on screen. You know what to do."),
            ("", "Who are you singing {title} with?"),
        ],
        "photo_dump": [
            ("", "Photo dump, {title} edition."),
            ("", "“{line}” and the photos that go with it."),
            ("", "Pick your favourite photo."),
            ("", "If {title} was a photo album."),
        ],
        "behind_the_scenes": [
            ("", "A closer look at {title}."),
            ("", "On repeat: “{line}”"),
            ("", "Small moments, big sound."),
            ("", "Stay for the whole thing."),
        ],
        "any": [
            ("chorus", "The chorus of {title}. Try not to hum it later."),
            ("loud", "Turn this one all the way up."),
            ("calm", "Headphones on, lights low."),
            ("", "Describe {title} in one word."),
            ("", "Send this to someone who needs {title} today."),
            ("", "First reaction? Tell me in the comments."),
            ("", "One listen is never enough."),
            ("", "Which second is your favourite?"),
            ("", "Save this for your next late night."),
            ("", "Where are you listening to {title}?"),
        ],
        "part": "{title}, part {n}.",
        "track": "the new track",
    },
    "ro": {
        "pov_lyrics": [
            ("", "„{line}” La cine te duce gândul?"),
            ("", "Versul la care mă tot întorc: „{line}”"),
            ("", "POV: {title} nu-ți mai iese din cap."),
            ("", "POV: tocmai ai găsit piesa pe care o pui pe repeat."),
        ],
        "drop_transition": [
            ("", "Așteaptă secunda {at}."),
            ("", "Dă sonorul tare. Intră la {at}."),
            ("", "Dă sonorul tare la partea asta din {title}."),
            ("", "Volumul sus înainte să apeși play."),
        ],
        "karaoke": [
            ("", "E rândul tău: „{line}”"),
            ("", "Cântă cu mine: „{line}”"),
            ("words", "Versurile sunt pe ecran. Știi ce ai de făcut."),
            ("", "Cu cine cânți {title}?"),
        ],
        "photo_dump": [
            ("", "Photo dump, ediția {title}."),
            ("", "„{line}” și pozele care merg cu versul."),
            ("", "Alege poza preferată."),
            ("", "Dacă {title} ar fi un album foto."),
        ],
        "behind_the_scenes": [
            ("", "{title}, mai de aproape."),
            ("", "Pe repeat: „{line}”"),
            ("", "Momente mici, sunet mare."),
            ("", "Rămâi până la final."),
        ],
        "any": [
            ("chorus", "Refrenul din {title}. Încearcă să nu-l fredonezi mai târziu."),
            ("loud", "Asta se ascultă cu volumul la maximum."),
            ("calm", "Căști pe urechi, lumina mică."),
            ("", "Descrie {title} într-un singur cuvânt."),
            ("", "Trimite-i cuiva care are nevoie azi de {title}."),
            ("", "Prima reacție? Scrie-mi în comentarii."),
            ("", "O singură ascultare nu ajunge."),
            ("", "Care e secunda ta preferată?"),
            ("", "Păstreaz-o pentru o noapte târzie."),
            ("", "Unde asculți {title}?"),
        ],
        "part": "{title}, partea {n}.",
        "track": "piesa nouă",
    },
}

FORMAT_TAGS = {
    "pov_lyrics": "#pov",
    "photo_dump": "#photodump",
    "karaoke": "#singalong",
    "behind_the_scenes": "#musicvideo",
}
MOOD_TAGS = {"chill": "#chillmusic", "hype": "#hype", "explosive": "#turnitup"}
LOUD, CALM = {"hype", "explosive"}, {"chill"}
POST_TIMES = ["19:00", "12:30", "20:30", "18:00"]
PLATFORMS = ("tiktok", "instagram_reels")
DAYS = 14


@dataclass
class Clip:
    """What the analysis says about one clip."""

    id: str
    template: str
    start: float | None
    end: float | None
    lines: list[str]
    drop: float | None  # seconds into the clip
    chorus: bool
    mood: str | None
    energy: float
    sung: bool


def language(analysis: dict) -> str:
    """ "ro" if the lyrics look Romanian, else "en"."""
    text = " ".join(ln.get("text") or "" for ln in analysis.get("lyrics") or []).lower()
    words = re.findall(r"[\w'-]+", text.replace("ş", "ș").replace("ţ", "ț"))
    ro = sum(w in RO_WORDS for w in words) + sum(1 for w in words if re.search("[ășțî]", w))
    en = sum(w in EN_WORDS for w in words)
    return "ro" if ro > en and ro >= 3 else "en"


def describe(clip: dict, analysis: dict, window: tuple[float, float] | None) -> Clip:
    info = Clip(clip["id"], clip["template"], None, None, [], None, False, None, 0.0, False)
    if not window:
        return info
    start, end = info.start, info.end = window
    inside = [
        ln
        for ln in analysis.get("lyrics") or []
        if ln.get("text") and ln.get("start", 0) < end and ln.get("end", 0) > start
    ]
    info.sung = bool(inside)
    # only quote what is heard: most of the line has to be inside the clip
    for ln in inside:
        heard = min(end, ln["end"]) - max(start, ln["start"])
        if heard >= 0.6 * (ln["end"] - ln["start"]) and (text := quotable(ln["text"])):
            info.lines.append(text)
    # a drop in the first two seconds is nothing to wait for
    drops = [d - start for d in analysis.get("drops") or [] if start + 2 <= d < end]
    info.drop = drops[0] if drops else None
    middle = (start + end) / 2
    info.chorus = any(
        s.get("label") == "chorus" and s.get("start", 0) <= middle < s.get("end", 0)
        for s in analysis.get("sections") or []
    )
    points = analysis.get("energy_per_sec") or []
    # the list can be sparse, so fall back to the last point before the clip
    near = [p for p in points if start <= p.get("sec", -1) < end] or [
        p for p in points if p.get("sec", 0) <= start
    ][-1:]
    if near:
        info.energy = sum(p.get("energy") or 0 for p in near) / len(near)
        moods = Counter(p["mood"] for p in near if p.get("mood"))
        info.mood = moods.most_common(1)[0][0] if moods else None
    return info


def quotable(text: str) -> str | None:
    """The line tidied up for a caption, or None if it would not read well."""
    text = " ".join(text.split()).strip(' ,.;:-"“”„')
    words = text.lower().split()
    if not 3 <= len(words) <= 12 or len(text) > 80 or RUDE.search(text):
        return None
    if len(set(words)) < 3:  # "la la la", "hey hey hey"
        return None
    return text[0].upper() + text[1:]


def clock(sec: float) -> str:
    return f"{int(sec) // 60}:{int(sec) % 60:02d}"


def captions(clips: list[Clip], lang: str, title: str | None) -> dict[str, str]:
    """A different caption for every clip."""
    texts = TEMPLATES[lang]
    name = title or texts["track"]
    used_templates: set[str] = set()
    used_lines: set[str] = set()
    out: dict[str, str] = {}
    for n, clip in enumerate(clips, start=1):
        facts = {
            "words": clip.sung,
            "chorus": clip.chorus,
            "loud": clip.mood in LOUD,
            "calm": clip.mood in CALM,
        }
        line = next((ln for ln in clip.lines if ln.lower() not in used_lines), None)
        chosen = texts["part"]
        for need, text in [*texts[clip.template], *texts["any"]]:
            if text in used_templates or (need and not facts[need]):
                continue
            if ("{line}" in text and not line) or ("{at}" in text and clip.drop is None):
                continue
            chosen = text
            used_templates.add(text)
            break
        if "{line}" in chosen:
            used_lines.add(line.lower())
        at = clock(clip.drop) if clip.drop is not None else ""
        caption = chosen.format(line=line, at=at, title=name, n=n)
        out[clip.id] = caption[0].upper() + caption[1:]
    return out


def hashtags(clip: Clip, lang: str, extra: list[str]) -> list[str]:
    tags = ["#newmusic", "#fyp"]
    if clip.template == "drop_transition":
        tags.append("#beatdrop" if clip.drop is not None else "#transition")
    else:
        tags.append(FORMAT_TAGS[clip.template])
    tags.append(MOOD_TAGS.get(clip.mood or ""))
    if lang == "ro":
        tags.append("#muzicaromaneasca")
    return list(dict.fromkeys(t for t in [*tags, *extra] if t))


def calendar(clips: list[Clip]) -> list[dict]:
    """Every clip once over 14 days: strongest first, look-alikes kept apart."""

    def strength(c: Clip) -> float:
        return c.energy + (1.0 if c.chorus else 0) + (0.8 if c.drop is not None else 0)

    def alike(a: Clip, b: Clip) -> int:
        same_part = None not in (a.start, b.start) and a.start < b.end and b.start < a.end
        return 2 * (a.template == b.template) + same_part

    left = sorted(clips, key=strength, reverse=True)
    order: list[Clip] = []
    while left:
        # a template that fills half of what is left has to go now, or it repeats later
        common, count = Counter(c.template for c in left).most_common(1)[0]
        due = [c for c in left if c.template == common] if 2 * count > len(left) else left
        # min keeps the first of equals, which is the strongest
        pick = min(due, key=lambda c: alike(c, order[-1])) if order else left[0]
        left.remove(pick)
        order.append(pick)

    n = len(order)
    plan = []
    for i, clip in enumerate(order):
        day = 1 + (round(i * (DAYS - 1) / (n - 1)) if 1 < n <= DAYS else i * DAYS // n)
        plan.append(
            {
                "day": day,
                "clip_id": clip.id,
                "platform": PLATFORMS[i % 2],
                "best_time": POST_TIMES[i % len(POST_TIMES)],
            }
        )
    return sorted(plan, key=lambda e: (e["day"], e["best_time"]))


def song_copy(
    clips: list[dict],
    analysis: dict,
    windows: dict[str, tuple[float, float]],
    title: str | None,
    extra_tags: list[str],
) -> dict:
    """Same shape as `copywriting.write_copy`."""
    lang = language(analysis)
    infos = [describe(c, analysis, windows.get(c["id"])) for c in clips]
    texts = captions(infos, lang, title)
    return {
        "clips": {
            c.id: {"caption": texts[c.id], "hashtags": hashtags(c, lang, extra_tags)} for c in infos
        },
        "calendar": calendar(infos),
    }
