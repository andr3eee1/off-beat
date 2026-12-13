"""SyncScout matches: brief -> ranked songs -> ad cuts -> the brand's ad with music -> quotes.

Works like the clip jobs in pipeline.py, but apart from them: its own folder
(STORAGE_DIR/matches), its own worker and its own state, so a match that fails or hangs
never touches a clip job. `match.json` keeps the state. Finished matches answer as before
after a restart; an interrupted one starts over when someone asks for it.

The songs and what is known about them come from the indexed catalogue (catalogue.py).
"""

from __future__ import annotations

import json
import logging
import math
import secrets
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from . import brief as briefs
from . import catalogue as catalogues
from . import joblog, matching, pipeline, quote
from .catalogue import Catalogue, Track
from .jobstore import MAX_ATTEMPTS as MAX_ATTEMPTS
from .jobstore import Cancelled, JobStore, Tracked, feed, read_saved, saved

log = logging.getLogger(__name__)

# status -> (progress at start, at the end, seconds it usually takes)
STAGES = {
    "queued": (0, 5, 5.0),
    "parsing_brief": (5, 20, 3.0),
    "ranking": (20, 45, 5.0),
    "cutting": (45, 70, 5.0),
    "syncing": (70, 90, 5.0),
    "quoting": (90, 99, 1.0),
}
CUT_WORKERS = 3  # songs cut at the same time


class MatchError(RuntimeError):
    """A failure with a message the brand can read."""


@dataclass
class Match(Tracked):
    id: str
    dir: Path
    brief: str
    length: int
    ad: Path | None = None
    parsed_brief: dict | None = None
    results: list[dict] = field(default_factory=list)

    @property
    def work(self) -> Path:
        """Where this attempt writes: ffmpeg from before a restart may still be running."""
        return self.dir / f"attempt_{self.attempt}"


class Matches(JobStore):
    state_file = "match.json"
    gave_up = "The server kept stopping during this match, send the brief again."

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or pipeline.storage_dir()
        self.matches: dict[str, Match] = {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="match")
        for path in sorted(self.root.glob("matches/*/match.json")):
            try:
                match = read_match(path)
            except Exception as e:
                log.warning("skipping the match in %s: %s", path.parent.name, e)
            else:
                self.matches[match.id] = match

    def create(
        self,
        brief: str,
        length: int,
        ad: tuple[str, BinaryIO] | None = None,
        owner: dict | None = None,
    ) -> Match:
        match_id = f"match_{secrets.token_hex(6)}"
        folder = self.root / "matches" / match_id
        folder.mkdir(parents=True)
        saved = pipeline.save(ad[1], folder / f"ad{Path(ad[0]).suffix.lower()}") if ad else None
        match = Match(match_id, folder, brief, length, saved, owner=owner)
        match.stage_started = time.monotonic()
        with self.lock:
            self.matches[match_id] = match
        self.save(match)
        with joblog.about(match):
            log.info("a %d s spot, %s an ad video", length, "with" if saved else "without")
        self.submit(match)
        return match

    # -- shared with the clip jobs, see jobstore.py ----------------------------

    def records(self) -> dict[str, Match]:
        return self.matches

    def save_state(self, match: Match) -> None:
        self.save(match)

    def first_stage(self, match: Match) -> str:
        return "parsing_brief"

    def forget_results(self, match: Match) -> None:
        match.parsed_brief, match.results = None, []

    def save(self, match: Match) -> None:
        """Write match.json. A full disk must not fail a match that is otherwise fine."""
        with self.lock:
            if self.matches.get(match.id) is not match:  # deleted meanwhile
                return
            state = {
                **saved(match),
                "id": match.id,
                "brief": match.brief,
                "length": match.length,
                "ad": match.ad.name if match.ad else None,
                "parsed_brief": match.parsed_brief,
                "results": match.results,
            }
        try:
            tmp = match.dir / "match.json.tmp"
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(match.dir / "match.json")
        except OSError as e:
            log.warning("%s: could not save its state: %s", match.id, e)

    # -- running -------------------------------------------------------------

    def set_stage(self, match: Match, status: str) -> None:
        self.enter(match, status, STAGES[status][0])

    def tick(self, match: Match) -> None:
        """Move the progress inside the current stage."""
        with self.lock:
            if match.status not in STAGES:
                return
            low, high, typical = STAGES[match.status]
            elapsed = time.monotonic() - match.stage_started
            eased = low + math.floor((high - low) * 0.95 * (1 - math.exp(-elapsed / typical)))
            moved = eased > match.progress
            match.progress = max(match.progress, eased)
        if moved:
            feed.publish(self, match)

    def run(self, match: Match) -> None:
        ended = threading.Event()

        def keep_ticking() -> None:
            while not ended.wait(0.5):
                self.tick(match)

        threading.Thread(target=keep_ticking, name="match-progress", daemon=True).start()
        try:
            self.work(match)
        finally:
            ended.set()

    def work(self, match: Match) -> None:
        try:
            match.work.mkdir(parents=True, exist_ok=True)
            self.set_stage(match, "parsing_brief")
            parsed = briefs.parse_brief(match.brief, match.length)
            with self.lock:
                match.parsed_brief = parsed

            self.set_stage(match, "ranking")
            catalogue = load_catalogue()
            results = matching.match(parsed, catalogue)

            self.set_stage(match, "cutting")
            results = self.cut(match, catalogue, results)

            if match.ad:
                self.set_stage(match, "syncing")
                self.sync(match, catalogue, results)

            self.set_stage(match, "quoting")
            tracks = {t.id: t for t in catalogue.tracks}
            for result in results:
                add_quote(result, tracks[result["track_id"]], parsed)
            with self.lock:
                self.stop_if_cancelled(match)
                match.results = results
                self.end(match, "done")
        except Exception as e:  # any failure ends the match as `failed` with a message
            known = isinstance(e, (MatchError, Cancelled))
            error = str(e) if known else "Something went wrong on our side, try again."
            with self.lock:
                self.end(match, "failed", error)
            log.warning("%s failed: %s", match.id, e, exc_info=not isinstance(e, Cancelled))
        self.save(match)
        feed.publish(self, match)

    def cut(self, match: Match, catalogue: Catalogue, results: list[dict]) -> list[dict]:
        """Add `cuts` to the songs that fit. A song that cannot be cut is left out."""

        def one(track: Track, result: dict) -> None:
            segments = ad_segments(catalogues.analysis(catalogue, track))
            cut_track(catalogue.audio(track), segments, track_dir(match, track.id))
            base = f"/brand/matches/{match.id}/tracks/{track.id}"
            result["cuts"] = {str(n): f"{base}/cuts/{n}" for n in briefs.LENGTHS}
            if segments[str(match.length)].get("short"):
                result["reasons"].append(f"The song is too short for a full {match.length} s cut.")

        for result in results:
            result.update(cuts={}, synced_video_url=None)
        errors = self.each_song(match, catalogue, results, one)
        if errors and len(errors) == sum(not matching.is_blocked(r) for r in results):
            raise MatchError("The songs could not be cut to length, try again.")
        kept = [r for r in results if r["track_id"] not in errors]
        for rank, result in enumerate(kept, 1):
            result["rank"] = rank
        return kept

    def sync(self, match: Match, catalogue: Catalogue, results: list[dict]) -> None:
        """Add the ad with each song on it. One song without it still can be used."""

        def one(track: Track, result: dict) -> None:
            folder = track_dir(match, track.id)
            segment = json.loads((folder / "segments.json").read_text())[str(match.length)]
            analysis = catalogues.analysis(catalogue, track) or {}
            lay_under_ad(analysis, catalogue.audio(track), match.ad, segment, folder)
            result["synced_video_url"] = f"/brand/matches/{match.id}/tracks/{track.id}/video"

        errors = self.each_song(match, catalogue, results, one)
        if errors and len(errors) == sum(not matching.is_blocked(r) for r in results):
            raise MatchError(
                "The ad video could not be used. Check that it plays, or leave it out."
            )

    def each_song(
        self,
        match: Match,
        catalogue: Catalogue,
        results: list[dict],
        work: Callable[[Track, dict], None],
    ) -> set[str]:
        """Run `work` for every song that fits, a few at once. Returns the ids that failed."""
        tracks = {t.id: t for t in catalogue.tracks}
        failed = set()

        def safe(result: dict) -> None:
            try:
                work(tracks[result["track_id"]], result)
            except Exception as e:
                log.warning(
                    "%s: %s left out of %s: %s", match.id, result["track_id"], match.status, e
                )
                failed.add(result["track_id"])

        with ThreadPoolExecutor(max_workers=CUT_WORKERS) as pool:
            list(pool.map(joblog.carry(safe), [r for r in results if not matching.is_blocked(r)]))
        return failed

    # -- reading -------------------------------------------------------------

    def get(self, match_id: str) -> Match | None:
        with self.lock:
            match = self.matches.get(match_id)
            resume = match is not None and match.interrupted
            if resume:
                match.interrupted = False
                match.stage_started = time.monotonic()
        if resume:
            self.resume(match)
        return match

    def status(self, match: Match) -> dict:
        self.tick(match)
        with self.lock:
            return {
                "match_id": match.id,
                "status": match.status,
                "progress": match.progress,
                "error": match.error,
                "parsed_brief": match.parsed_brief,
                "results": match.results if match.status == "done" else [],
            }

    def cut_path(self, match: Match, track_id: str, length: str) -> Path | None:
        result = self.result(match, track_id)
        if result is None or length not in result["cuts"]:
            return None
        return cut_file(track_dir(match, track_id), length)

    def video_path(self, match: Match, track_id: str) -> Path | None:
        result = self.result(match, track_id)
        if result is None or not result["synced_video_url"]:
            return None
        return track_dir(match, track_id) / "synced.mp4"

    def result(self, match: Match, track_id: str) -> dict | None:
        """The finished result of a song, so a made-up id never becomes a path."""
        found = self.status(match)["results"]
        return next((r for r in found if r["track_id"] == track_id), None)


def read_match(path: Path) -> Match:
    state = json.loads(path.read_text(encoding="utf-8"))
    return Match(
        id=state["id"],
        dir=path.parent,
        brief=state["brief"],
        length=state["length"],
        ad=path.parent / state["ad"] if state["ad"] else None,
        parsed_brief=state["parsed_brief"],
        results=state["results"],
        **read_saved(state, path),
    )


# -- the steps ---------------------------------------------------------------------------


def load_catalogue() -> Catalogue:
    try:
        catalogue = catalogues.load()
    except catalogues.CatalogueError as e:
        log.error("%s", e)
        raise MatchError("The song catalogue is not set up on this server.") from e
    here = [t for t in catalogue.tracks if catalogue.audio(t).is_file()]
    if len(here) < len(catalogue.tracks):
        log.warning("songs without their audio file: %s", catalogues.missing(catalogue))
    if not here:
        raise MatchError("The song catalogue has no audio on this server.")
    return Catalogue(catalogue.folder, here)


def track_dir(match: Match, track_id: str) -> Path:
    return match.work / "tracks" / track_id


def cut_file(folder: Path, length: int | str) -> Path:
    return folder / f"cut_{length}s.mp3"  # the name render's adcuts gives it


def ad_segments(analysis: dict | None) -> dict[str, dict]:
    """Audio's {length: {start, end}}, with something for every length.

    Audio leaves a length out when the song has no bars to cut on. Then the cut starts at
    the hook, or at the start of the song.
    """
    analysis = analysis or {}
    segments = {}
    if analysis.get("downbeats") and analysis.get("duration_sec"):
        segments = matching.audio_module("adsegments").pick_segments(analysis)
    start = float((analysis.get("hook") or {}).get("start") or 0)
    end = float(analysis.get("duration_sec") or math.inf)
    for n in briefs.LENGTHS:
        if str(n) not in segments:
            at = max(0.0, min(start, end - n)) if end < math.inf else start
            segments[str(n)] = {"start": at, "end": min(at + n, end), "short": end - at < n}
    return segments


def render_tool(name: str, args: list[str], log_file: Path) -> None:
    cmd = [pipeline.uv_bin(), "run", "--directory", str(pipeline.RENDER_DIR), "python", "-m"]
    pipeline.run_stage([*cmd, f"offbeat_render.{name}", *args], log_file, lambda: None)


def cut_track(audio: Path, segments: dict, folder: Path) -> None:
    """Render's 30/15/6 s cuts of a song, as cut_<length>s.mp3."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "segments.json"
    path.write_text(json.dumps(segments))
    render_tool("adcuts", [str(audio), str(path), "-o", str(folder)], folder / "cuts.log")
    for n in briefs.LENGTHS:
        if not cut_file(folder, n).is_file():
            raise RuntimeError(f"no {n} s cut")


def lay_under_ad(analysis: dict, audio: Path, ad: Path, segment: dict, folder: Path) -> None:
    """Render's copy of the ad with the song on it, as synced.mp4."""
    # ASCII only: render reads the file in the system's encoding
    path = folder / "analysis.json"
    path.write_text(json.dumps(analysis))
    args = [str(path), str(audio), str(ad), "-o", str(folder / "synced.mp4")]
    args += ["--start", str(segment["start"]), "--end", str(segment["end"])]
    render_tool("adsync", args, folder / "sync.log")


def add_quote(result: dict, track: Track, parsed: dict) -> None:
    """Price and licence for a song that fits; a blocked one has neither."""
    if matching.is_blocked(result):
        result.update(quote=None, licence_text=None)
        return
    price = quote.quote(track, parsed)
    result.update(quote=price, licence_text=quote.licence_text(track, parsed, price))
