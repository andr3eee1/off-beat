"""The catalogue SyncScout matches brands against: songs with their rights.

A catalogue is a folder with the audio files and a `catalogue.json`. The default
folder is STORAGE_DIR/catalogue, which git ignores: audio is never committed.
`api/catalogue.example.json` is a complete example with invented songs.

    uv run python -m offbeat_api.catalogue check [folder]
    uv run --extra vibe python -m offbeat_api.catalogue index [folder]

`check` validates the file. `index` also listens to every song, once, and saves what a
match needs: the vectors for the vibe search (vibe.py) in STORAGE_DIR/vibe/catalogue.npz,
and the audio analysis with the lyrics in STORAGE_DIR/vibe/analysis/<id>.json. The analysis
takes up to a few minutes per song. Unchanged songs are skipped the next time.

One entry of `tracks` in catalogue.json:
- id: short name used in urls; letters, digits, - and _.
- file: the audio file, relative to the folder.
- title, artist
- genres: lower case, for example ["indie pop"].
- vocals: female | male | mixed | instrumental.
- energy: low | medium | high.
- tier: A | B | C, how expensive the song is.
- master: who owns the recording.
- writers, publishers: {name, share}. The shares are percents of the publishing
  side (half of a licence fee); writers and publishers together make 100.
- licences (optional): what is already licensed, {category, exclusive, until,
  territories}. `category` is one of CATEGORIES in brief.py if it fits, so it matches what
  a brief says. `until` is the last day, territories are country codes or "WW".
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from . import vibe
from .pipeline import analyze_track, lyrics_enabled, storage_dir

FILE = "catalogue.json"

Text = Annotated[str, Field(min_length=1)]
LowerText = Annotated[str, Field(min_length=1, pattern=r"^[^A-Z]+$")]


class CatalogueError(RuntimeError):
    pass


class Entry(BaseModel):
    # a misspelt field is an error, not a right that goes missing
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class Share(Entry):
    name: Text
    share: float = Field(ge=0.1, le=100)  # less would be 0% of a fee after rounding


class Licence(Entry):
    category: LowerText
    exclusive: bool
    until: date
    territories: list[Annotated[str, Field(pattern=r"^[A-Z]{2}$")]] = Field(min_length=1)


class Track(Entry):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    file: Text
    title: Text
    artist: Text
    genres: list[LowerText] = Field(min_length=1)
    vocals: Literal["female", "male", "mixed", "instrumental"]
    energy: Literal["low", "medium", "high"]
    tier: Literal["A", "B", "C"]
    master: Text
    writers: list[Share] = Field(min_length=1)
    publishers: list[Share] = []
    licences: list[Licence] = []

    @field_validator("file")
    @classmethod
    def inside_the_folder(cls, value: str) -> str:
        for path in (PurePosixPath(value), PureWindowsPath(value)):
            if path.anchor or ".." in path.parts:
                raise ValueError("must be a path inside the catalogue folder")
        if Path(value).suffix.lower() not in vibe.AUDIO_EXTS:
            raise ValueError(f"must be one of {', '.join(sorted(vibe.AUDIO_EXTS))}")
        return value

    @model_validator(mode="after")
    def shares_make_100(self) -> Track:
        total = sum(s.share for s in [*self.writers, *self.publishers])
        if abs(total - 100) > 0.01:
            raise ValueError(f"writers and publishers must add up to 100, not {total:g}")
        return self


@dataclass(frozen=True)
class Catalogue:
    folder: Path
    tracks: list[Track]

    def audio(self, track: Track) -> Path:
        return self.folder / track.file


def default_folder() -> Path:
    return storage_dir() / "catalogue"


def index_path() -> Path:
    return storage_dir() / "vibe" / "catalogue.npz"


def analysis_path(track: Track) -> Path:
    return storage_dir() / "vibe" / "analysis" / f"{track.id}.json"


def load(path: Path | None = None) -> Catalogue:
    """Read and check a catalogue: a folder, or a JSON file. Reports every bad entry.

    Whether the audio files exist is not checked here, see `missing`.
    """
    path = Path(path) if path else default_folder()
    if path.is_dir() or path.suffix.lower() != ".json":
        path = path / FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise CatalogueError(f"no catalogue at {path}") from None
    except (OSError, ValueError) as e:
        raise CatalogueError(f"cannot read {path}: {e}") from None
    entries = data.get("tracks") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        raise CatalogueError(f"{path}: needs a list of `tracks`")

    tracks, problems = [], []
    for n, entry in enumerate(entries, 1):
        name = entry.get("id") or entry.get("title") if isinstance(entry, dict) else None
        try:
            tracks.append(Track.model_validate(entry))
        except ValidationError as e:
            for error in e.errors():
                where = ".".join(str(part) for part in error["loc"])
                message = error["msg"].removeprefix("Value error, ")
                label = f"track {n} ({name})" if name else f"track {n}"
                problems.append(f"{label}: {where + ': ' if where else ''}{message}")
    for field in ("id", "file"):
        counts = Counter(getattr(t, field).lower() for t in tracks)
        problems += [f"{field} used twice: {value}" for value, n in counts.items() if n > 1]
    if problems:
        raise CatalogueError("\n  ".join([f"{path} has problems:", *problems]))
    return Catalogue(path.resolve().parent, tracks)


def missing(catalogue: Catalogue) -> list[str]:
    """The audio files that are in catalogue.json but not in the folder."""
    return [t.file for t in catalogue.tracks if not catalogue.audio(t).is_file()]


def build_index(catalogue: Catalogue, embedder: vibe.Embedder) -> tuple[vibe.Index, list[str]]:
    """Index the catalogue's songs, only those, and save it. Returns the errors too."""
    previous = vibe.Index.load(index_path()) if index_path().is_file() else None
    errors = [f"missing audio: {name}" for name in missing(catalogue)]
    files = [catalogue.audio(t) for t in catalogue.tracks if catalogue.audio(t).is_file()]
    if not files:
        raise CatalogueError(f"none of the audio files are in {catalogue.folder}")
    index, unreadable = vibe.index_files(files, embedder, previous)
    index.save(index_path())
    return index, errors + unreadable


def analysis_stamp(catalogue: Catalogue, track: Track, lyrics: bool) -> str:
    return f"{vibe.stamp(catalogue.audio(track))}-{'lyrics' if lyrics else 'no-lyrics'}"


def analyse(catalogue: Catalogue, analyze=analyze_track) -> list[str]:
    """Analyse every song that is new or changed. Returns the errors."""
    errors = []
    for track in catalogue.tracks:
        audio, out = catalogue.audio(track), analysis_path(track)
        if not audio.is_file():
            continue  # build_index reports it
        stamp, known = analysis_stamp(catalogue, track, lyrics_enabled()), out.with_suffix(".stamp")
        if out.is_file() and known.is_file() and known.read_text() == stamp:
            continue
        print(f"analysing {track.id}", file=sys.stderr)
        out.parent.mkdir(parents=True, exist_ok=True)
        known.unlink(missing_ok=True)
        try:
            analyze(audio, out, lambda: None)
        except (RuntimeError, OSError, ValueError) as e:  # a failed stage, no uv, bad JSON
            errors.append(f"cannot analyse {track.file}: {e}")
        else:
            known.write_text(stamp)
    return errors


def analysis(catalogue: Catalogue, track: Track) -> dict | None:
    """The saved analysis; None if there is none or the song has changed since."""
    out = analysis_path(track)
    try:
        # made with or without lyrics: one without them just has an empty list
        stamps = [analysis_stamp(catalogue, track, lyrics) for lyrics in (True, False)]
        if out.with_suffix(".stamp").read_text() in stamps:
            return json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    return None


def main(
    argv: list[str] | None = None, make_embedder=vibe.open_embedder, analyze=analyze_track
) -> int:
    parser = argparse.ArgumentParser(prog="offbeat_api.catalogue", description="SyncScout songs")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in [("check", "validate catalogue.json"), ("index", "listen to every song")]:
        command = sub.add_parser(name, help=text)
        command.add_argument("folder", type=Path, nargs="?", help=f"default: {default_folder()}")
    args = parser.parse_args(argv)

    try:
        catalogue = load(args.folder)
        result = {"tracks": len(catalogue.tracks)}
        if args.command == "check":
            errors = [f"missing audio: {name}" for name in missing(catalogue)]
        else:
            index, errors = build_index(catalogue, make_embedder(vibe.model_name()))
            errors += analyse(catalogue, analyze)
            result |= {"indexed": len(index.paths), "index": str(index_path())}
    except (CatalogueError, vibe.VibeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps({**result, "errors": errors}, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
