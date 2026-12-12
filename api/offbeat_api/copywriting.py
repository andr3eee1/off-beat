"""Captions, hashtags and the 2-week posting calendar for a job's clips.

One Claude call writes the copy for every clip and plans the 14 days, using
what the audio analysis knows about each clip (section, lyrics, drop, mood).
The answer comes back through a forced tool call, so it is plain JSON, and is
then cleaned up to fit the contract.

Anything the model leaves out or gets wrong falls back to fixed copy per
template, so a job never fails here: no key, a timeout or a bad answer only
means plainer captions.

Settings (env):
- ANTHROPIC_API_KEY: without it the fixed copy is used.
- OFFBEAT_LLM: "0" turns the LLM off.
- OFFBEAT_LLM_MODEL: model id (default claude-sonnet-5-5).
- OFFBEAT_LLM_TIMEOUT: seconds before giving up on the call (default 45).
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections import Counter

from .mock import CAPTIONS, TEMPLATE_HASHTAG, two_week_plan

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-sonnet-5-5"
PLATFORMS = ("tiktok", "instagram_reels")
MAX_HASHTAGS = 8
MAX_CAPTION = 300
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

TEMPLATE_NOTES = {
    "pov_lyrics": "POV text over the clip with one lyric line",
    "photo_dump": "artist photos changing on every beat",
    "drop_transition": "builds up and cuts hard on the drop",
    "karaoke": "lyrics on screen, words light up as they are sung",
    "behind_the_scenes": "the artist's own footage cut on downbeats",
}

SYSTEM = """You write social posts for music artists promoting a new track on \
TikTok and Instagram Reels. Write in the artist's own voice: first person, \
casual, short, the way an artist actually posts. No corporate tone, no \
"check out", no emoji spam (at most one emoji per caption), never invent \
facts about the artist (tour dates, collabs, labels).

Each caption fits its clip: quote or play on the lyric the clip shows, tease \
the drop on drop clips, invite people to sing along on karaoke clips, and so \
on. Every caption is different. Keep each under 150 characters.

Hashtags: 4 to 7 per clip, lowercase, mix one or two broad tags (#newmusic, \
#fyp) with tags for the genre, mood and the clip's format, plus the artist \
and track tags when given.

Calendar: plan days 1 to 14 of the release. Every clip is posted exactly once; \
day 1 opens with the strongest clip (the hook or the drop). Spread the rest so \
there are no long gaps, use at most two posts on one day, alternate tiktok and \
instagram_reels, and pick evening or lunch times (HH:MM, 24h) when the \
audience is online. Answer only by calling the tool."""

TOOL = {
    "name": "save_posts",
    "description": "Save the caption and hashtags for every clip and the 14-day plan.",
    "input_schema": {
        "type": "object",
        "required": ["clips", "calendar"],
        "properties": {
            "clips": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["id", "caption", "hashtags"],
                    "properties": {
                        "id": {"type": "string"},
                        "caption": {"type": "string"},
                        "hashtags": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
            "calendar": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["day", "clip_id", "platform", "best_time"],
                    "properties": {
                        "day": {"type": "integer", "minimum": 1, "maximum": 14},
                        "clip_id": {"type": "string"},
                        "platform": {"type": "string", "enum": list(PLATFORMS)},
                        "best_time": {"type": "string", "description": "HH:MM, 24h"},
                    },
                },
            },
        },
    },
}


def tag(text: str | None) -> str | None:
    word = "".join(ch for ch in (text or "") if ch.isalnum())
    return f"#{word.lower()}" if word else None


def write_copy(
    clips: list[dict],
    analysis: dict,
    artist_name: str | None = None,
    track_title: str | None = None,
    windows: dict[str, tuple[float, float]] | None = None,
    client=None,
) -> dict:
    """Return {"clips": {clip_id: {"caption", "hashtags"}}, "calendar": [...]}.

    `windows` maps a clip id to the (start, end) seconds it covers in the track.
    `client` is an Anthropic client; tests pass a fake one.
    """
    fallback = fixed_copy(clips, artist_name, track_title)
    if not clips or not llm_enabled(client):
        return fallback
    try:
        answer = ask_llm(clips, analysis, artist_name, track_title, windows or {}, client)
    except Exception as e:  # network, auth, timeout, rate limit: keep the fixed copy
        log.warning("copy LLM call failed, using fixed copy: %s", e)
        return fallback
    return merge(answer, fallback, clips, artist_name, track_title)


def llm_enabled(client) -> bool:
    if client is not None:
        return True
    if os.environ.get("OFFBEAT_LLM", "1") == "0":
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def fixed_copy(clips: list[dict], artist_name: str | None, track_title: str | None) -> dict:
    extra = [t for t in (tag(artist_name), tag(track_title)) if t]
    title = f'"{track_title}"' if track_title else "the new track"
    per_clip = {}
    for i, clip in enumerate(clips):
        caption = CAPTIONS[i % len(CAPTIONS)]
        if i == 0:
            caption = f"{title} is out now. {caption}"
        per_clip[clip["id"]] = {
            "caption": caption,
            "hashtags": ["#newmusic", "#fyp", TEMPLATE_HASHTAG[clip["template"]], *extra],
        }
    return {"clips": per_clip, "calendar": two_week_plan([], clips)}


# -- prompt -------------------------------------------------------------------


def ask_llm(clips, analysis, artist_name, track_title, windows, client) -> dict:
    if client is None:
        import anthropic

        client = anthropic.Anthropic(
            timeout=float(os.environ.get("OFFBEAT_LLM_TIMEOUT", "45")), max_retries=1
        )
    resp = client.messages.create(
        model=os.environ.get("OFFBEAT_LLM_MODEL", DEFAULT_MODEL),
        max_tokens=4096,
        system=SYSTEM,
        tools=[TOOL],
        tool_choice={"type": "tool", "name": TOOL["name"]},
        messages=[
            {
                "role": "user",
                "content": prompt(clips, analysis, artist_name, track_title, windows),
            }
        ],
    )
    for block in resp.content:
        if getattr(block, "type", None) == "tool_use" and block.name == TOOL["name"]:
            return block.input if isinstance(block.input, dict) else {}
    raise ValueError(f"no {TOOL['name']} call in the answer (stop: {resp.stop_reason})")


def prompt(clips, analysis, artist_name, track_title, windows) -> str:
    track = {
        "artist": artist_name or "unknown (do not make up a name)",
        "title": track_title or "unknown (call it 'the new track')",
        "bpm": analysis.get("bpm"),
        "length_sec": analysis.get("duration_sec"),
        "mood": overall_mood(analysis),
        "hook_lyrics": lyrics_between(analysis, analysis.get("hook") or {}),
    }
    rows = []
    for clip in clips:
        row = {
            "id": clip["id"],
            "format": f"{clip['template']}: {TEMPLATE_NOTES.get(clip['template'], '')}",
            "length_sec": clip.get("duration_sec"),
        }
        window = windows.get(clip["id"])
        if window:
            start, end = window
            row["section"] = section_at(analysis, (start + end) / 2)
            row["has_drop"] = any(start <= d <= end for d in analysis.get("drops") or [])
            row["mood"] = mood_between(analysis, start, end)
            row["lyrics"] = lyrics_between(analysis, {"start": start, "end": end})
        rows.append(row)
    return (
        "Track:\n"
        + json.dumps(track, ensure_ascii=False, indent=1)
        + f"\n\nClips ({len(rows)}), each needs a caption, hashtags and one calendar slot:\n"
        + json.dumps(rows, ensure_ascii=False, indent=1)
    )


def lyrics_between(analysis: dict, window: dict) -> str:
    start, end = window.get("start"), window.get("end")
    if start is None or end is None:
        return ""
    lines = [
        ln["text"].strip()
        for ln in analysis.get("lyrics") or []
        if ln.get("text") and ln.get("end", 0) > start and ln.get("start", 0) < end
    ]
    return " / ".join(lines)[:400]


def section_at(analysis: dict, t: float) -> str | None:
    for s in analysis.get("sections") or []:
        if s.get("start", 0) <= t < s.get("end", 0):
            return s.get("label")
    return None


def mood_between(analysis: dict, start: float, end: float) -> str | None:
    points = [p for p in analysis.get("energy_per_sec") or [] if p.get("mood")]
    inside = [p["mood"] for p in points if start <= p.get("sec", -1) <= end]
    if inside:
        return Counter(inside).most_common(1)[0][0]
    before = [p for p in points if p.get("sec", 0) <= start]
    return before[-1]["mood"] if before else None


def overall_mood(analysis: dict) -> list[str]:
    moods = Counter(p["mood"] for p in analysis.get("energy_per_sec") or [] if p.get("mood"))
    return [m for m, _ in moods.most_common(3)]


# -- cleaning the answer ------------------------------------------------------


def merge(answer: dict, fallback: dict, clips, artist_name, track_title) -> dict:
    ids = [c["id"] for c in clips]
    must_have = [t for t in (tag(artist_name), tag(track_title)) if t]

    per_clip = {}
    given = {c.get("id"): c for c in answer.get("clips") or [] if isinstance(c, dict)}
    for clip_id in ids:
        item = given.get(clip_id) or {}
        caption = clean_caption(item.get("caption"))
        hashtags = clean_hashtags(item.get("hashtags"), must_have)
        if not caption or len(hashtags) < 2:
            per_clip[clip_id] = fallback["clips"][clip_id]
            continue
        per_clip[clip_id] = {"caption": caption, "hashtags": hashtags}

    calendar = clean_calendar(answer.get("calendar"), ids)
    if calendar is None:
        calendar = fallback["calendar"]
    return {"clips": per_clip, "calendar": calendar}


def clean_caption(text) -> str:
    if not isinstance(text, str):
        return ""
    text = " ".join(text.split())
    if len(text) > MAX_CAPTION:
        text = text[:MAX_CAPTION].rsplit(" ", 1)[0].rstrip(",;:") + "..."
    return text


def clean_hashtags(tags, must_have: list[str]) -> list[str]:
    out: list[str] = []
    for raw in tags if isinstance(tags, list) else []:
        t = tag(raw) if isinstance(raw, str) else None
        if t and t not in out:
            out.append(t)
    out = out[:MAX_HASHTAGS]
    for t in must_have:
        if t not in out:
            out.append(t)
    return out


def clean_calendar(entries, ids: list[str]) -> list[dict] | None:
    """Valid entries only, one per clip; missing clips go on the emptiest days.

    Returns None when the answer is unusable, so the fixed plan is used.
    """
    if not isinstance(entries, list):
        return None
    known = set(ids)
    plan: list[dict] = []
    seen: set[str] = set()
    for e in entries:
        if not isinstance(e, dict):
            continue
        clip_id = e.get("clip_id")
        try:
            day = int(e.get("day"))
        except (TypeError, ValueError):
            continue
        if clip_id not in known or clip_id in seen or not 1 <= day <= 14:
            continue
        platform = e.get("platform") if e.get("platform") in PLATFORMS else PLATFORMS[0]
        best_time = clean_time(e.get("best_time"))
        plan.append({"day": day, "clip_id": clip_id, "platform": platform, "best_time": best_time})
        seen.add(clip_id)
    if len(plan) < len(ids) / 2:
        return None

    per_day = Counter(e["day"] for e in plan)
    for n, clip_id in enumerate(i for i in ids if i not in seen):
        day = min(range(1, 15), key=lambda d: (per_day[d], d))
        per_day[day] += 1
        plan.append(
            {
                "day": day,
                "clip_id": clip_id,
                "platform": PLATFORMS[n % 2],
                "best_time": "19:00",
            }
        )
    return sorted(plan, key=lambda e: (e["day"], e["best_time"]))


def clean_time(value) -> str:
    m = TIME_RE.match(str(value or "").strip())
    if not m:
        return "19:00"
    return f"{int(m.group(1)):02d}:{m.group(2)}"
