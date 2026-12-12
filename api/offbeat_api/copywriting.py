"""Captions, hashtags and the 2-week posting calendar for a job's clips.

One Gemini call writes the copy for every clip and plans the 14 days, using
what the audio analysis knows about each clip (section, lyrics, drop, mood).
The answer is JSON that follows ANSWER_SCHEMA, and is then cleaned up to fit
the contract.

Anything the model leaves out or gets wrong falls back to copy built from the
analysis (songcopy.py), so a job never fails here: no key, a timeout or a bad
answer only means plainer captions.

Settings (env):
- GEMINI_API_KEY: without it the fallback copy is used.
- OFFBEAT_LLM: "0" turns the LLM off.
- OFFBEAT_LLM_MODEL: model id (default gemini-3.5-flash-lite).
- OFFBEAT_LLM_TIMEOUT: seconds before giving up on the call (default 45).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter

from .songcopy import song_copy

log = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.5-flash-lite"
API_URL = "https://generativelanguage.googleapis.com/v1beta"
RETRY_CODES = (429, 500, 503)  # busy or over the limit: one more try
RETRY_SEC = 3.0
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
facts about the artist (tour dates, collabs, labels). Write in the language of \
the lyrics.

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
audience is online."""

ANSWER_SCHEMA = {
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
}


class Gemini:
    """The one Gemini API call this needs, so no SDK has to be installed."""

    def __init__(self, key: str, timeout: float) -> None:
        self.key = key
        self.timeout = timeout

    def generate(self, model: str, body: dict) -> dict:
        request = urllib.request.Request(
            f"{API_URL}/models/{model}:generateContent",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.key},
        )
        for last_try in (False, True):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.load(response)
            except urllib.error.HTTPError as e:
                if last_try or e.code not in RETRY_CODES:
                    raise RuntimeError(f"Gemini answered {e.code}: {error_text(e)}") from None
            time.sleep(RETRY_SEC)
        raise AssertionError("unreachable")


def error_text(e: urllib.error.HTTPError) -> str:
    try:
        return str(json.load(e)["error"]["message"])[:300]
    except Exception:
        return str(e.reason)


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
    `client` stands in for `Gemini` in tests.
    """
    fallback = fallback_copy(clips, analysis, artist_name, track_title, windows)
    if not clips or not llm_enabled(client):
        log.warning("captions are written without the LLM (no GEMINI_API_KEY or OFFBEAT_LLM=0)")
        return fallback
    try:
        answer = ask_llm(clips, analysis, artist_name, track_title, windows or {}, client)
    except Exception as e:  # network, auth, timeout, rate limit: keep the fallback copy
        log.warning("copy LLM call failed, using the fallback copy: %s", e)
        return fallback
    return merge(answer, fallback, clips, artist_name, track_title)


def llm_enabled(client) -> bool:
    if client is not None:
        return True
    if os.environ.get("OFFBEAT_LLM", "1") == "0":
        return False
    return bool((os.environ.get("GEMINI_API_KEY") or "").strip())


def fallback_copy(clips, analysis, artist_name=None, track_title=None, windows=None) -> dict:
    extra = [t for t in (tag(artist_name), tag(track_title)) if t]
    return song_copy(clips, analysis, windows or {}, track_title, extra)


# -- prompt -------------------------------------------------------------------


def ask_llm(clips, analysis, artist_name, track_title, windows, client) -> dict:
    text = prompt(clips, analysis, artist_name, track_title, windows)
    return ask_json(SYSTEM, text, ANSWER_SCHEMA, client)


def ask_json(system: str, text: str, schema: dict, client=None, timeout: float = 45) -> dict:
    """One question to the model, answered with JSON that follows `schema`."""
    if client is None:
        timeout = float(os.environ.get("OFFBEAT_LLM_TIMEOUT") or timeout)
        client = Gemini(os.environ["GEMINI_API_KEY"].strip(), timeout)
    response = client.generate(
        os.environ.get("OFFBEAT_LLM_MODEL") or DEFAULT_MODEL,
        {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {
                "maxOutputTokens": 8192,
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "thinkingConfig": {"thinkingLevel": "low"},
            },
        },
    )
    return read_answer(response)


def read_answer(response: dict) -> dict:
    candidate = (response.get("candidates") or [{}])[0]
    parts = (candidate.get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    try:
        answer = json.loads(text)
    except ValueError:
        why = candidate.get("finishReason") or response.get("promptFeedback")
        raise ValueError(f"no usable answer (stop: {why})") from None
    if not isinstance(answer, dict):
        raise ValueError("the answer is not an object")
    return answer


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


def load_env() -> None:
    """Read `.env` from the repo root, for the commands that try the LLM."""
    from .demo import REPO_ROOT, parse_env_file

    env_file = REPO_ROOT / ".env"
    if env_file.is_file():
        for name, value in parse_env_file(env_file.read_text(encoding="utf-8")).items():
            if value:
                os.environ.setdefault(name, value)


def main() -> int:
    """Try the key and the model on the sample song and print the captions."""
    from .demo import REPO_ROOT

    sys.stdout.reconfigure(errors="replace")  # a Windows console may not have the emoji
    load_env()
    if not llm_enabled(None):
        print("GEMINI_API_KEY is not set (or OFFBEAT_LLM=0): jobs use the fallback copy")
        return 1
    mocks = REPO_ROOT / "contracts" / "mocks"
    analysis = json.loads((mocks / "audio_analysis.mock.json").read_text(encoding="utf-8"))
    clips = [
        {"id": f"c{i:02d}", "template": template, "duration_sec": 12.0}
        for i, template in enumerate([*TEMPLATE_NOTES] * 2, start=1)
    ]
    windows = {c["id"]: (i * 8.0, i * 8.0 + 12) for i, c in enumerate(clips)}
    started = time.monotonic()
    try:
        answer = ask_llm(clips, analysis, None, None, windows, None)
    except Exception as e:
        print(f"failed, jobs would use the fallback copy: {e}")
        return 1
    fallback = fallback_copy(clips, analysis, windows=windows)
    copy = merge(answer, fallback, clips, None, None)
    for clip_id, item in copy["clips"].items():
        print(clip_id, item["caption"], *item["hashtags"])
    own = sum(copy["clips"][c["id"]] != fallback["clips"][c["id"]] for c in clips)
    print(f"{own} of {len(clips)} captions by the LLM in {time.monotonic() - started:.1f} s")
    return 0 if own else 1


if __name__ == "__main__":
    raise SystemExit(main())
