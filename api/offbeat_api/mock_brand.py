"""Mock SyncScout matches: the result in contracts/mocks, on a timer.

Every match ends on that result whatever the brief says, so web can build its
whole flow before the real matching is wired in. Cuts are a plain tone.
"""

from __future__ import annotations

import json
import math
import secrets
import tempfile
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path

from . import mock

MATCH_MOCK = mock.REPO_ROOT / "contracts" / "mocks" / "brand_match.mock.json"
MOCK_ID = "match_mock_001"
LENGTHS = (30, 15, 6)
RATE = 8000

# (status, seconds it takes, progress when it ends)
STEPS = [
    ("queued", 1.0, 5),
    ("parsing_brief", 2.0, 20),
    ("ranking", 2.0, 45),
    ("cutting", 2.0, 70),
    ("syncing", 2.0, 90),
    ("quoting", 1.0, 99),
]


@dataclass
class MockMatch:
    id: str
    created_at: float
    length: int = 30
    has_ad: bool = True
    brief: str = ""


class MockMatches:
    def __init__(self) -> None:
        self.matches: dict[str, MockMatch] = {}

    def create(self, length: int, has_ad: bool, brief: str = "") -> MockMatch:
        match = MockMatch(f"match_{secrets.token_hex(6)}", mock.now(), length, has_ad, brief)
        self.matches[match.id] = match
        return match

    def get(self, match_id: str) -> MockMatch | None:
        if match_id == MOCK_ID:
            return MockMatch(MOCK_ID, float("-inf"))
        return self.matches.get(match_id)


def match_status(match: MockMatch) -> dict:
    # the ids in the mock's urls become this match's id
    text = MATCH_MOCK.read_text(encoding="utf-8").replace(MOCK_ID, match.id)
    result = json.loads(text)
    result["parsed_brief"]["length"] = match.length
    if not match.has_ad:
        for track in result["results"]:
            track["synced_video_url"] = None

    left = mock.now() - match.created_at
    done = 0
    for status, seconds, progress in STEPS:
        if status == "syncing" and not match.has_ad:
            continue
        if left < seconds:
            result["status"] = status
            result["progress"] = round(done + max(0.0, left) / seconds * (progress - done))
            result["results"] = []
            if status in ("queued", "parsing_brief"):
                result["parsed_brief"] = None
            return result
        left -= seconds
        done = progress
    return result


def find_track(match: MockMatch, track_id: str) -> dict | None:
    tracks = match_status(match)["results"]
    return next((t for t in tracks if t["track_id"] == track_id), None)


def tone(seconds: int) -> Path:
    """A quiet tone as a WAV file, made once."""
    path = Path(tempfile.gettempdir()) / f"offbeat-mock-cut-{seconds}.wav"
    if not path.is_file():
        step = 2 * math.pi * 220 / RATE
        samples = array("h", (int(4000 * math.sin(step * i)) for i in range(seconds * RATE)))
        tmp = path.with_name(f"{path.name}.{secrets.token_hex(4)}")
        with wave.open(str(tmp), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(RATE)
            f.writeframes(samples.tobytes())
        tmp.replace(path)
    return path
