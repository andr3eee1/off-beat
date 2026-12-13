"""Rank the catalogue for a brand's brief.

    uv run --extra vibe python -m offbeat_api.matching "30s spot for a beer brand, upbeat"

Every song gets a score from three things:
- vibe: how close it sounds to the brief's moods (vibe.py). Only the order within the
  catalogue means something, so the closest song gets 1 and the furthest 0.
- vocals and energy: what catalogue.json says against what the brief asks.

Flags, with the contract's kinds. `block` filters a song out, `warn` only tells:
- licence: block when an exclusive licence for the same category still runs in one of the
  brief's territories, or when the brand wants exclusivity and a competitor has the song.
- lyrics: block when a line has something the brief excludes. Warn when the lyrics of a
  sung song could not be checked, so nobody takes silence for a clean song. The scan knows
  Romanian and English words; the reason it gives says so.
- genre: block when the song is of an excluded genre, warn when it is only close to one.

The songs must be indexed first (catalogue.py). Without the `vibe` extra or the index the
ranking still works, from vocals and energy alone.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import sys
import threading
from datetime import date
from functools import cache

from . import brief as briefs
from . import catalogue as catalogues
from . import copywriting, vibe
from .catalogue import Catalogue, Licence, Track
from .pipeline import AUDIO_DIR

log = logging.getLogger(__name__)

WEIGHTS = {"vibe": 0.5, "vocals": 0.3, "energy": 0.2}
GENRE_WARN_COST = 0.15
MAX_FITS = 5  # more than a brand wants to listen to
MAX_BLOCKED = 5
LEVELS = ("low", "medium", "high")
# "not EDM" also means none of these; plain "electronic" may or may not be
EDM = {"edm", "house", "techno", "trance", "dubstep", "drum and bass"}
TOPICS = {"alcohol": "alcohol", "drugs": "drugs", "explicit": "explicit language"}

_embedder: vibe.Embedder | None = None
_embedder_lock = threading.Lock()


# -- what goes into the ranking ----------------------------------------------------------


def embedder(name: str) -> vibe.Embedder:
    """The CLAP model, loaded once: it takes several seconds."""
    global _embedder
    with _embedder_lock:
        if _embedder is None or _embedder.name != name:
            _embedder = vibe.open_embedder(name)
        return _embedder


def warm_up() -> None:
    """Load the model before the first brief needs it, if this server has a catalogue."""
    if not catalogues.index_path().is_file():
        return
    try:
        embedder(vibe.Index.load(catalogues.index_path()).model).text("music")
    except Exception as e:
        log.warning("the vibe search will not be used: %s", e)


def vibe_query(brief: dict) -> str:
    """A description of the song, the way CLAP's training captions are written."""
    moods = ", ".join(brief["moods"])
    voice = {"female": "female vocals", "male": "male vocals", "instrumental": "no vocals"}
    text = f"{moods} music" if moods else "music"
    if brief["energy"] != "medium":
        text += f" with {brief['energy']} energy"
    if brief["vocals"] in voice:
        text += f", {voice[brief['vocals']]}"
    return text


def vibe_scores(catalogue: Catalogue, brief: dict, make_embedder=embedder) -> dict[str, float]:
    """Song id -> 0..1, furthest to closest to the brief. Empty when there is no vibe search."""
    try:
        index = vibe.Index.load(catalogues.index_path())
        query = make_embedder(index.model).text(vibe_query(brief))
    except Exception as e:  # no index, no torch, no download: rank without it
        log.warning("ranking without the vibe search: %s", e)
        return {}
    ids = {str(catalogue.audio(t)): t.id for t in catalogue.tracks}
    found = index.search(query, top=len(index.paths))
    scores = {ids[r["path"]]: r["score"] for r in found if r["path"] in ids}
    if not scores:
        log.warning("ranking without the vibe search: index the catalogue again")
        return {}
    low, high = min(scores.values()), max(scores.values())
    return {k: (v - low) / (high - low) if high > low else 0.5 for k, v in scores.items()}


@cache
def audio_module(name: str):
    """One of audio's plain Python files. Loaded by file: its package would need librosa."""
    path = AUDIO_DIR / "offbeat_audio" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"offbeat_audio_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# -- flags -------------------------------------------------------------------------------


def flag(kind: str, severity: str, detail: str, at_sec: float | None = None) -> dict:
    out = {"kind": kind, "severity": severity, "detail": detail}
    return out if at_sec is None else {**out, "at_sec": at_sec}


def shared_territories(licence: Licence, brief: dict) -> list[str]:
    theirs, ours = licence.territories, brief["territories"]
    if "WW" in theirs:
        return list(ours)
    if "WW" in ours:
        return list(theirs)
    return [t for t in theirs if t in ours]


def licence_flags(track: Track, brief: dict, today: date) -> list[dict]:
    flags = []
    for licence in track.licences:
        shared = shared_territories(licence, brief)
        if not shared or licence.until < today:
            continue
        where = briefs.territory_names(shared)
        where = where if where == "worldwide" else f"in {where}"
        what = "Exclusive licence" if licence.exclusive else "Licence"
        detail = f"{what} for {licence.category} {where} until {licence.until}."
        if licence.category == brief["category"]:
            if licence.exclusive or brief["exclusive"]:
                flags.append(flag("licence", "block", detail))
        elif brief["exclusive"]:
            detail += " It limits how exclusive a new deal can be."
            flags.append(flag("licence", "warn", detail))
        elif licence.exclusive and brief["category"] is None:
            detail += " The brief does not say what the brand sells."
            flags.append(flag("licence", "warn", detail))
    return flags


def lyrics_flags(track: Track, brief: dict, analysis: dict | None) -> list[dict]:
    excluded = brief["lyric_exclusions"]
    if not excluded:
        return []
    lines = (analysis or {}).get("lyrics") or []
    if not lines:
        if track.vocals == "instrumental":
            return []
        return [flag("lyrics", "warn", "The lyrics could not be checked: listen before using it.")]
    scan = audio_module("lyricscan")
    categories, words = scan.split_exclusions(excluded)
    hits = scan.scan_lyrics(lines, words=words, categories=categories)
    flags = []
    for topic in dict.fromkeys(h["category"] for h in hits):
        first, *more = [h for h in hits if h["category"] == topic]
        what = TOPICS.get(topic) or f'"{first["word"]}"'
        detail = f'Mentions {what}: "{first["line"].strip()}"'
        detail += f" and {len(more)} more." if more else "."
        flags.append(flag("lyrics", "block", detail, first["at_sec"]))
    return flags


def genre_flags(track: Track, brief: dict) -> list[dict]:
    excluded = set(brief["genres_excluded"])
    banned = excluded | (EDM if excluded & {"edm", "electronic"} else set())
    for genre in track.genres:
        if genre in banned:
            return [flag("genre", "block", f"It is {genre}, which the brief rules out.")]
    near = banned | ({"electronic"} if "edm" in excluded else set())
    for genre in track.genres:
        for other in sorted(near):
            if f" {other} " in f" {genre} ":
                detail = f"It is {genre}, close to what the brief rules out."
                return [flag("genre", "warn", detail)]
    return []


# -- ranking -----------------------------------------------------------------------------


def vocals_fit(track: Track, brief: dict) -> float:
    asked = brief["vocals"]
    if asked in ("any", track.vocals):
        return 1.0
    return 0.6 if track.vocals == "mixed" and asked != "instrumental" else 0.0


def energy_fit(track: Track, brief: dict) -> float:
    return 1 - abs(LEVELS.index(track.energy) - LEVELS.index(brief["energy"])) / 2


def reasons(track: Track, brief: dict, vibes: dict, flags: list[dict], checked: bool) -> list[str]:
    """Why it fits, and plainly what does not."""
    out = []
    moods = ", ".join(brief["moods"][:3])
    if moods and vibes.get(track.id, 0) == 1:
        out.append(f"The closest in the catalogue to the sound of the brief: {moods}.")
    elif moods and vibes.get(track.id, 0) >= 0.6:
        out.append(f"Sounds close to the brief: {moods}.")

    voice = "Instrumental" if track.vocals == "instrumental" else f"{track.vocals} vocals"
    voice = voice[0].upper() + voice[1:]
    asked = brief["vocals"]
    if asked != "any":
        fit = vocals_fit(track, brief)
        wanted = "an instrumental" if asked == "instrumental" else f"a {asked} vocal"
        if fit == 1:
            out.append(f"{voice}, as asked.")
        elif fit > 0:
            out.append(f"{voice}, so {wanted} is part of it.")
        else:
            out.append(f"{voice}, while the brief asks for {wanted}.")

    gap = LEVELS.index(track.energy) - LEVELS.index(brief["energy"])
    if gap == 0:
        out.append(f"{track.energy.capitalize()} energy, like the brief.")
    else:
        out.append(f"{'More' if gap > 0 else 'Less'} energy than the brief asks for.")

    if checked and not any(f["kind"] == "lyrics" for f in flags):
        topics = [TOPICS.get(t, t) for t in brief["lyric_exclusions"]]
        # the scan knows these two languages: it would miss a drink in any other
        found = f"No {' or '.join(topics)} found in the lyrics"
        out.append(f"{found} (Romanian and English words checked).")
    return out


def rank(
    brief: dict,
    catalogue: Catalogue,
    vibes: dict[str, float],
    analyses: dict[str, dict | None],
    today: date | None = None,
) -> list[dict]:
    """Songs in the contract's shape, best first and blocked ones last.

    Only what matching knows: `cuts`, `quote` and the rest are added by the next steps.
    """
    today = today or date.today()
    scored = []
    for track in catalogue.tracks:
        analysis = analyses.get(track.id)
        flags = [
            *licence_flags(track, brief, today),
            *lyrics_flags(track, brief, analysis),
            *genre_flags(track, brief),
        ]
        score = WEIGHTS["vocals"] * vocals_fit(track, brief)
        score += WEIGHTS["energy"] * energy_fit(track, brief)
        score += WEIGHTS["vibe"] * vibes.get(track.id, 0)
        score -= GENRE_WARN_COST * any(f["kind"] == "genre" for f in flags)
        checked = bool(brief["lyric_exclusions"] and (analysis or {}).get("lyrics"))
        result = {
            "track_id": track.id,
            "title": track.title,
            "artist": track.artist,
            "reasons": reasons(track, brief, vibes, flags, checked),
            "flags": flags,
        }
        scored.append((is_blocked(result), -score, result))
    scored.sort(key=lambda s: s[:2])  # stable: equal songs stay in catalogue order
    fits = [r for blocked, _, r in scored if not blocked][:MAX_FITS]
    blocked = [r for blocked, _, r in scored if blocked][:MAX_BLOCKED]
    return [{**r, "rank": n} for n, r in enumerate([*fits, *blocked], 1)]


def is_blocked(result: dict) -> bool:
    return any(f["severity"] == "block" for f in result["flags"])


def match(brief: dict, catalogue: Catalogue | None = None, make_embedder=embedder) -> list[dict]:
    """Rank the indexed catalogue for a parsed brief. Raises CatalogueError without one."""
    catalogue = catalogue or catalogues.load()
    vibes = vibe_scores(catalogue, brief, make_embedder)
    analyses = {t.id: catalogues.analysis(catalogue, t) for t in catalogue.tracks}
    return rank(brief, catalogue, vibes, analyses)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="offbeat_api.matching", description="Songs for a brief")
    parser.add_argument("brief")
    parser.add_argument("--length", type=int, choices=briefs.LENGTHS, default=30)
    args = parser.parse_args(argv)
    copywriting.load_env()
    parsed = briefs.parse_brief(args.brief, args.length)
    try:
        results = match(parsed)
    except catalogues.CatalogueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps({"parsed_brief": parsed, "results": results}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
