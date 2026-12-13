"""How good is a vibe space? Checks if the nearest songs share mood tags (#171).

    uv run python -m offbeat_api.vibe_bench score clap.npz
    uv run python -m offbeat_api.vibe_bench score clap.npz ours.npz

The second one also says how much better `ours` is than `clap`, on the same songs.

A vectors file is an .npz with one row per song, or per window of a song:
- `vectors`: numbers, any size
- `ids`, `artists`: text. Rows with the same id are averaged into one song.
- `tags`: the moods of the song, separated by "|"
- `splits`: "train", "validation" or "test"
- `paths` (only for `triplets`): where the audio is

Every song asks for its nearest ones among the songs of other artists: a model must not
score well because it knows the voice or the recording.
- precision@10: how many of the 10 nearest share at least one tag
- nDCG@10: the same, but sharing more of the tags and coming first counts more

People can check it too, on triplets "does A feel closer to B or to C?":

    uv run python -m offbeat_api.vibe_bench triplets clap.npz --out storage/vibe/triplets
    uv run python -m offbeat_api.vibe_bench people clap.npz storage/vibe/triplets answers-*.json

The first makes a folder with short cuts of the songs and a page to listen and answer. Send
it whole to each person; they open index.html and send back the file it saves. The second says
how often the vectors choose like most people did. Needs ffmpeg.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .vibe import Head, VibeError, unit

TOP = 10
RANDOM_ORDERS = 5
RESAMPLES = 1000
CUT_SEC = 20  # of each song people hear


@dataclass
class Songs:
    """One unit vector per song."""

    ids: list[str]
    artists: np.ndarray
    tags: list[frozenset[str]]
    vectors: np.ndarray
    paths: list[str] | None = None


def load(path: Path, split: str = "test", head: Head | None = None) -> Songs:
    """The songs of one split that have tags, or of every split with "all". A `head` goes over
    every window first, like in vibe.py."""
    try:
        with np.load(path, allow_pickle=False) as data:
            rows = {name: data[name] for name in data.files}
    except (OSError, ValueError) as e:
        raise VibeError(f"cannot read {path}: {e}") from None
    missing = {"vectors", "ids", "artists", "tags", "splits"} - rows.keys()
    if missing:
        raise VibeError(f"{path} has no {', '.join(sorted(missing))}")
    if len({len(r) for r in rows.values() if r.ndim}) != 1:
        raise VibeError(f"{path}: its lists do not have the same length")
    if not np.isfinite(rows["vectors"]).all():
        raise VibeError(f"{path} has vectors with numbers missing")

    keep = rows["tags"] != ""
    if split != "all":
        keep &= rows["splits"] == split
    if not keep.any():
        raise VibeError(f"{path} has no songs with tags in the split {split!r}")
    rows = {name: r[keep] for name, r in rows.items() if r.ndim}
    if head is not None:
        rows["vectors"] = head(rows["vectors"])
    ids, first, song = np.unique(rows["ids"], return_index=True, return_inverse=True)
    sums = np.zeros((len(ids), rows["vectors"].shape[1]))
    np.add.at(sums, song, unit(rows["vectors"].astype(float)))
    return Songs(
        ids=ids.tolist(),
        artists=rows["artists"][first],
        tags=[frozenset(t.split("|")) for t in rows["tags"][first]],
        vectors=unit(sums),
        paths=rows["paths"][first].tolist() if "paths" in rows else None,
    )


# -- mood tags ---------------------------------------------------------------------------


def shared_tags(songs: Songs) -> np.ndarray:
    """For every two songs, the tags they share out of all the tags they have, 0 to 1.
    -1 for songs of the same artist, which are left out."""
    names = sorted(frozenset().union(*songs.tags))
    has = np.array([[name in tags for name in names] for tags in songs.tags], dtype=float)
    both = has @ has.T
    count = has.sum(axis=1)
    shared = both / (count[:, None] + count[None, :] - both)
    shared[songs.artists[:, None] == songs.artists[None, :]] = -1
    return shared


def per_song(vectors: np.ndarray, shared: np.ndarray) -> np.ndarray:
    """precision@10 and nDCG@10 of every song. NaN when no other song shares a tag."""
    closeness = np.where(shared < 0, -np.inf, vectors @ vectors.T)
    weights = 1 / np.log2(np.arange(2, TOP + 2))
    scores = np.full((len(vectors), 2), np.nan)
    for i, gains in enumerate(shared):
        others = int((gains >= 0).sum())
        if gains.max(initial=0) <= 0:
            continue
        top = min(TOP, others)
        nearest = gains[np.argsort(-closeness[i], kind="stable")[:top]]
        best = np.sort(gains)[::-1][:top]
        scores[i] = (nearest > 0).mean(), nearest @ weights[:top] / (best @ weights[:top])
    return scores


def margin(scores: np.ndarray, artists: np.ndarray) -> np.ndarray:
    """Half of the 95% interval of each mean. Whole artists are drawn again, because songs
    of one artist are alike and say less than as many songs of different ones."""
    _, group = np.unique(artists, return_inverse=True)
    sums = np.zeros((group.max() + 1, scores.shape[1]))
    np.add.at(sums, group, scores)
    sizes = np.bincount(group)
    drawn = np.random.default_rng(0).integers(len(sizes), size=(RESAMPLES, len(sizes)))
    means = sums[drawn].sum(axis=1) / sizes[drawn].sum(axis=1)[:, None]
    low, high = np.percentile(means, [2.5, 97.5], axis=0)
    return (high - low) / 2


def summary(scores: np.ndarray, artists: np.ndarray) -> dict:
    names = ("precision@10", "ndcg@10")
    spread = margin(scores, artists)
    return {
        name: {"mean": round(float(m), 4), "margin": round(float(s), 4)}
        for name, m, s in zip(names, scores.mean(axis=0), spread, strict=True)
    }


def score(files: list[Path], split: str = "test") -> dict:
    """The metrics of every file, next to a random order and to the first file."""
    first = load(files[0], split)
    shared = shared_tags(first)
    asked = shared.max(axis=1) > 0
    if not asked.any():
        raise VibeError("no two songs of different artists share a tag")
    artists = first.artists[asked]

    rng = np.random.default_rng(0)
    orders = [rng.normal(size=(len(first.ids), 64)) for _ in range(RANDOM_ORDERS)]
    chance = np.mean([per_song(unit(v), shared)[asked] for v in orders], axis=0)
    result = {
        "split": split,
        "songs": int(asked.sum()),
        "artists": len(set(artists.tolist())),
        "random": summary(chance, artists),
    }
    base = None
    for path in files:
        songs = load(path, split)
        same = (songs.ids, songs.tags) == (first.ids, first.tags)
        if not same or (songs.artists != first.artists).any():
            raise VibeError(f"{path} and {files[0]} do not have the same songs")
        scores = per_song(songs.vectors, shared)[asked]
        result[str(path)] = summary(scores, artists)
        if base is None:
            base = scores
        else:
            result[str(path)]["better_by"] = summary(scores - base, artists)
    return result


# -- people ------------------------------------------------------------------------------


def make_triplets(songs: Songs, count: int, seed: int = 0) -> list[dict]:
    """Songs A, B and C of three artists. One of B and C shares a tag with A, the other does
    not. No model takes part in choosing them, so none has an advantage."""
    shared = shared_tags(songs)
    rng = np.random.default_rng(seed)
    triplets = []
    for a in rng.permutation(len(songs.ids)):
        near, far = np.flatnonzero(shared[a] > 0), np.flatnonzero(shared[a] == 0)
        if not len(near) or not len(far):
            continue
        b = rng.choice(near)
        far = far[songs.artists[far] != songs.artists[b]]
        if not len(far):
            continue
        pair = [b, rng.choice(far)]
        rng.shuffle(pair)
        triplets.append({k: songs.ids[i] for k, i in zip("abc", (a, *pair), strict=True)})
        if len(triplets) == count:
            return triplets
    raise VibeError(f"only {len(triplets)} triplets can be made from these songs")


PAGE = """<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Which one feels closer?</title>
<style>body{font:16px system-ui;max-width:40rem;margin:2rem auto;padding:0 1rem}
fieldset{margin:1rem 0}audio{width:100%}label{display:block;margin:.5rem 0}</style>
<h1>Which one feels closer to A?</h1>
<p>Go by the mood, not by the voice, the instruments or the language. Skip one if you
cannot tell.</p>
<form><label>Your name <input id="name" required></label><div id="list"></div>
<button>Save my answers</button></form>
<script>
const triplets = TRIPLETS;
const list = document.getElementById("list");
triplets.forEach((t, i) => {
  const box = list.appendChild(document.createElement("fieldset"));
  box.appendChild(document.createElement("legend")).textContent = `${i + 1} / ${triplets.length}`;
  for (const k of ["a", "b", "c"]) {
    const label = box.appendChild(document.createElement("label"));
    if (k !== "a") {
      const pick = label.appendChild(document.createElement("input"));
      Object.assign(pick, {type: "radio", name: `t${i}`, value: k});
    }
    label.append(k.toUpperCase());
    const player = box.appendChild(document.createElement("audio"));
    Object.assign(player, {controls: true, preload: "none", src: t[k]});
  }
});
document.querySelector("form").onsubmit = (e) => {
  e.preventDefault();
  const data = new FormData(e.target);
  const answers = triplets.map((_, i) => data.get(`t${i}`));
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(answers)]));
  link.download = `answers-${document.getElementById("name").value.replace(/\\W+/g, "-")}.json`;
  link.click();
};
</script></html>
"""


def cut_song(source: Path, out: Path) -> None:
    """A short piece from the middle of a song."""
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise VibeError("ffmpeg not found on PATH")
    probe = [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0"]
    length = subprocess.run([*probe, str(source)], capture_output=True, text=True).stdout.strip()
    try:
        start = max(0.0, (float(length) - CUT_SEC) / 2)
    except ValueError:
        raise VibeError(f"cannot read {source}") from None
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-y", "-ss", f"{start:.2f}", "-i", str(source)]
    # no metadata: the title would say more than the sound
    cmd += ["-t", str(CUT_SEC), "-vn", "-map_metadata", "-1", "-b:a", "128k", str(out)]
    if subprocess.run(cmd, capture_output=True).returncode != 0:
        raise VibeError(f"cannot read {source}")


def write_triplets(songs: Songs, folder: Path, count: int) -> None:
    if songs.paths is None:
        raise VibeError("the file has no `paths`, so there is nothing to listen to")
    audio = dict(zip(songs.ids, songs.paths, strict=True))
    triplets = make_triplets(songs, count)
    folder.mkdir(parents=True, exist_ok=True)
    cuts = {}
    for song in (song for t in triplets for song in t.values()):
        if song not in cuts:
            cuts[song] = f"{len(cuts) + 1:03d}.mp3"
            cut_song(Path(audio[song]), folder / cuts[song])
    urls = [{k: cuts[song] for k, song in t.items()} for t in triplets]
    (folder / "triplets.json").write_text(json.dumps(triplets, indent=1), encoding="utf-8")
    page = PAGE.replace("TRIPLETS", json.dumps(urls))
    (folder / "index.html").write_text(page, encoding="utf-8")


def read_json(path: Path) -> list:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise VibeError(f"cannot read {path}: {e}") from None
    if not isinstance(value, list):
        raise VibeError(f"{path} is not a list")
    return value


def compare_with_people(songs: Songs, triplets: list[dict], answers: list[list]) -> dict:
    """How often the vectors choose like most people. Ties and skipped ones are left out."""
    if any(len(a) != len(triplets) for a in answers):
        raise VibeError("the answers are for other triplets")
    row = {song: i for i, song in enumerate(songs.ids)}
    if any(t[k] not in row for t in triplets for k in "abc"):
        raise VibeError("the file does not have all the songs of the triplets")
    right, alike = [], []
    for n, t in enumerate(triplets):
        votes = Counter(a[n] for a in answers if a[n] in ("b", "c"))
        if votes["b"] == votes["c"]:
            continue
        a, b, c = (songs.vectors[row[t[k]]] for k in "abc")
        chosen = "b" if a @ b > a @ c else "c"
        most, count = votes.most_common(1)[0]
        right.append(chosen == most)
        alike.append(count / votes.total())
    if not right:
        raise VibeError("no triplet has an answer that most people agree on")
    return {
        "people": len(answers),
        "triplets": len(right),
        "vectors_agree": round(float(np.mean(right)), 4),
        "people_agree": round(float(np.mean(alike)), 4),
    }


# -- command line ------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="offbeat_api.vibe_bench", description="Test vibe vectors")
    sub = parser.add_subparsers(dest="command", required=True)
    p_score = sub.add_parser("score", help="do the nearest songs share mood tags?")
    p_score.add_argument("files", type=Path, nargs="+", help="the first one is the baseline")
    p_make = sub.add_parser("triplets", help="make a page where people compare songs")
    p_make.add_argument("file", type=Path)
    p_make.add_argument("--out", type=Path, required=True)
    p_make.add_argument("--count", type=int, default=50)
    p_people = sub.add_parser("people", help="do the vectors choose like people?")
    p_people.add_argument("file", type=Path)
    p_people.add_argument("folder", type=Path, help="the --out of `triplets`")
    p_people.add_argument("answers", type=Path, nargs="+")
    for p in (p_score, p_make, p_people):
        p.add_argument("--split", default="test", choices=["train", "validation", "test", "all"])
    args = parser.parse_args(argv)

    try:
        if args.command == "score":
            result = score(args.files, args.split)
        elif args.command == "triplets":
            write_triplets(load(args.file, args.split), args.out, args.count)
            result = {"open": str(args.out / "index.html")}
        else:
            triplets = read_json(args.folder / "triplets.json")
            answers = [read_json(p) for p in args.answers]
            result = compare_with_people(load(args.file, args.split), triplets, answers)
    except VibeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
