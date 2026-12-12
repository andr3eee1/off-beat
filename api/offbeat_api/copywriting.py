"""Captions, hashtags and the 2-week posting calendar for a job's clips.

For now this is a fixed set of lines per template; the LLM version (issue #19)
replaces `write_copy` and keeps its signature and return shape.
"""

from __future__ import annotations

from .mock import CAPTIONS, TEMPLATE_HASHTAG, two_week_plan


def tag(text: str | None) -> str | None:
    word = "".join(ch for ch in (text or "") if ch.isalnum())
    return f"#{word.lower()}" if word else None


def write_copy(
    clips: list[dict],
    analysis: dict,
    artist_name: str | None = None,
    track_title: str | None = None,
) -> dict:
    """Return {"clips": {clip_id: {"caption", "hashtags"}}, "calendar": [...]}."""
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
