"""CLAP vectors and mood tags of the MTG-Jamendo songs, for vibe_bench.py and training (#172).

    uv run --extra vibe python -m offbeat_api.vibe_data ../storage/vibe/jamendo

The folder needs, from https://github.com/MTG/mtg-jamendo-dataset:
- `autotagging_moodtheme-{train,validation,test}.tsv`, from data/splits/split-0
- `autotagging_moodtheme_audio-low_sha256_tracks.txt`, from data/download
- `tars/`: any of the 100 archives autotagging_moodtheme_audio-low-XX.tar

It writes `clap.npz` there, with one row per 10 s window (vibe_bench.py describes the file).
The songs go to `audio/` and the vectors of each one to `windows/`, so it can be stopped and
started again, and new archives only add their own songs.

The songs are for non-commercial research only, and so is a model trained on them. Nothing in
the folder may go in git.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tarfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .vibe import ClapEmbedder, Embedder, VibeError, load_audio, model_name, split_windows, unit

SPLITS = ("train", "validation", "test")
SUMS = "autotagging_moodtheme_audio-low_sha256_tracks.txt"


@dataclass
class Song:
    id: str
    artist: str
    tags: list[str]
    split: str
    file: str  # in the archives, like 24/3524.low.mp3


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        raise VibeError(f"{path} is missing, see the top of vibe_data.py") from None


def read_songs(folder: Path) -> dict[str, Song]:
    """Every tagged song by its file. Stops if an artist is in two splits: a model could then
    do well on the test by knowing the artist."""
    songs, split_of = {}, {}
    for split in SPLITS:
        for line in read_text(folder / f"autotagging_moodtheme-{split}.tsv").splitlines()[1:]:
            track, artist, _, path, _, *tags = line.split("\t")
            if split_of.setdefault(artist, split) != split:
                raise VibeError(f"{artist} is in two splits")
            file = path.removesuffix(".mp3") + ".low.mp3"
            songs[file] = Song(track, artist, [t.split("---")[-1] for t in tags], split, file)
    return songs


def unpack(folder: Path, songs: dict[str, Song]) -> Iterator[tuple[Song, Path]]:
    """The songs in the archives, each one saved as `audio/<id>.mp3` and checked."""
    lines = read_text(folder / SUMS).splitlines()
    sums = {file: digest for digest, file in (line.split(maxsplit=1) for line in lines)}
    archives = sorted((folder / "tars").glob("*.tar"))
    if not archives:
        raise VibeError(f"no archives in {folder / 'tars'}, see the top of vibe_data.py")
    (folder / "audio").mkdir(exist_ok=True)
    for archive in archives:
        with tarfile.open(archive) as tar:
            for member in tar:
                song = songs.get(member.name)
                if song is None or not member.isfile():
                    continue
                path = folder / "audio" / f"{song.id}.mp3"
                if not path.is_file() or path.stat().st_size != member.size:
                    data = tar.extractfile(member).read()
                    if hashlib.sha256(data).hexdigest() != sums.get(song.file):
                        raise VibeError(f"{song.file} in {archive.name} is damaged")
                    path.write_bytes(data)
                yield song, path


def song_vectors(path: Path, embedder: Embedder, saved: Path) -> np.ndarray:
    """One unit vector per window, kept in `saved` for the next time."""
    if saved.is_file():
        return np.load(saved)
    vectors = unit(embedder.audio(split_windows(load_audio(path)))).astype(np.float32)
    tmp = saved.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        np.save(f, vectors)
    tmp.replace(saved)
    return vectors


def build(folder: Path, embedder: Embedder) -> dict:
    songs = read_songs(folder)
    cache = folder / "windows" / embedder.name.replace("/", "--")
    cache.mkdir(parents=True, exist_ok=True)
    rows, vectors, errors = [], [], []
    done = dict.fromkeys(SPLITS, 0)
    for song, path in unpack(folder, songs):
        try:
            windows = song_vectors(path, embedder, cache / f"{song.id}.npy")
        except VibeError as e:
            errors.append(str(e))
            continue
        vectors.append(windows)
        row = (song.id, song.artist, "|".join(song.tags), song.split, str(path.resolve()))
        rows += [row] * len(windows)
        done[song.split] += 1
        if sum(done.values()) % 50 == 0:
            print(f"{sum(done.values())} songs", file=sys.stderr, flush=True)
    if not rows:
        raise VibeError("no tagged songs in the archives")

    names = ("ids", "artists", "tags", "splits", "paths")
    columns = {n: np.array(c) for n, c in zip(names, zip(*rows, strict=True), strict=True)}
    out, tmp = folder / "clap.npz", folder / "clap.npz.tmp"
    with open(tmp, "wb") as f:
        np.savez(f, model=np.array(embedder.name), vectors=np.concatenate(vectors), **columns)
    tmp.replace(out)
    return {"file": str(out), "songs": done, "windows": len(rows), "errors": errors}


def main(argv: list[str] | None = None, make_embedder=ClapEmbedder) -> int:
    parser = argparse.ArgumentParser(prog="offbeat_api.vibe_data", description="Vibe vectors")
    parser.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    try:
        result = build(args.folder, make_embedder(model_name()))
    except (VibeError, tarfile.TarError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
