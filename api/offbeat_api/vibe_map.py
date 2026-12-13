"""A map of songs where a similar vibe sits together: one HTML file to open in a browser (#174).

    uv run python -m offbeat_api.vibe_map catalogue [folder]
    uv run python -m offbeat_api.vibe_map vectors clap.npz --split test

The first is the SyncScout catalogue, after `offbeat_api.catalogue index`, coloured by energy.
The second is a file of vibe_data.py, coloured by its most common moods. `--out` says where
the page goes (default STORAGE_DIR/vibe/map.html). It has no audio, only names.

Squeezing hundreds of numbers into two distorts distances: songs that touch on the map are
alike, but the map cannot show every pair right. So the nearest songs the page lists when one
is clicked come from the full vectors.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import catalogue as catalogues
from . import vibe, vibe_bench
from .pipeline import storage_dir
from .vibe import VibeError, unit

NEAREST = 5
COLOURS = 3  # more cannot all be told apart on a map; the rest is grey
MOST = 3000  # songs: the layout compares every two


@dataclass
class Dot:
    title: str
    artist: str
    group: str  # what colours it
    tags: list[str] = field(default_factory=list)


def spread_for(distances: np.ndarray, neighbours: float) -> np.ndarray:
    """How likely each song picks each other one as a neighbour, `neighbours` of them or so."""
    n = len(distances)
    out = np.zeros((n, n))
    for i in range(n):
        d = np.delete(distances[i], i)
        low, high, beta = 0.0, np.inf, 1.0
        for _ in range(50):
            p = np.exp(-(d - d.min()) * beta)
            p /= p.sum()
            size = np.exp(-(p * np.log(np.maximum(p, 1e-300))).sum())
            if abs(size - neighbours) < 1e-3:
                break
            if size > neighbours:
                low, beta = beta, beta * 2 if high == np.inf else (beta + high) / 2
            else:
                high, beta = beta, (low + beta) / 2
        out[i, np.arange(n) != i] = p
    return out


def layout(vectors: np.ndarray, steps: int = 600) -> np.ndarray:
    """A place from 0 to 1 for every song: t-SNE, started from the two main directions."""
    n = len(vectors)
    centred = vectors - vectors.mean(axis=0)
    u, s, _ = np.linalg.svd(centred, full_matrices=False)
    y = np.zeros((n, 2))
    k = min(2, len(s))
    y[:, :k] = u[:, :k] * s[:k]
    if n >= 8:
        y = y / max(y.std(), 1e-12) * 1e-2
        p = spread_for(np.maximum(2 - 2 * vectors @ vectors.T, 0), min(30, (n - 1) / 3))
        p = np.maximum((p + p.T) / (2 * n), 1e-12)
        move, gain, rate = np.zeros_like(y), np.ones_like(y), max(n / 48, 10.0)
        for step in range(steps):
            apart = np.square(y).sum(axis=1)
            near = 1 / (1 + np.maximum(apart[:, None] + apart[None] - 2 * y @ y.T, 0))
            np.fill_diagonal(near, 0)
            q = np.maximum(near / near.sum(), 1e-12)
            pull = (p * (12 if step < 200 else 1) - q) * near
            slope = 4 * (pull.sum(axis=1)[:, None] * y - pull @ y)
            gain = np.where(np.sign(slope) != np.sign(move), gain + 0.2, gain * 0.8).clip(0.01)
            move = (0.5 if step < 200 else 0.8) * move - rate * gain * slope
            y = y + move - (y + move).mean(axis=0)
    size = (y.max(axis=0) - y.min(axis=0)).max()
    return (y - (y.max(axis=0) + y.min(axis=0)) / 2) / (size or 1.0) + 0.5


def nearest(vectors: np.ndarray) -> list[list[list]]:
    """For every song, [place in the list, closeness] of the closest ones."""
    close = vectors @ vectors.T
    np.fill_diagonal(close, -np.inf)
    top = min(NEAREST, len(vectors) - 1)
    order = np.argsort(-close, axis=1, kind="stable")[:, :top]
    return [
        [[int(j), round(float(row[j]), 3)] for j in js]
        for row, js in zip(close, order, strict=True)
    ]


def page(dots: list[Dot], vectors: np.ndarray, coloured: str) -> str:
    if len(dots) < 2:
        raise VibeError("a map needs at least 2 songs")
    if len(dots) > MOST:
        raise VibeError(f"a map can have at most {MOST} songs, not {len(dots)}")
    vectors = unit(np.asarray(vectors, dtype=float))
    counts = Counter(d.group for d in dots)
    groups = [g for g, _ in sorted(counts.items(), key=lambda c: (-c[1], c[0]))][:COLOURS]
    songs = [
        {"title": d.title, "artist": d.artist, "group": d.group, "tags": d.tags, "near": near}
        | {"x": round(float(x), 4), "y": round(float(y), 4)}
        for d, near, (x, y) in zip(dots, nearest(vectors), layout(vectors), strict=True)
    ]
    data = json.dumps({"songs": songs, "groups": groups, "coloured": coloured})
    # so no title can end the script
    return PAGE.replace("DATA", data.replace("<", "\\u003c"))


def of_catalogue(folder: Path | None) -> tuple[list[Dot], np.ndarray, str]:
    catalogue = catalogues.load(folder)
    index = vibe.Index.load(catalogues.index_path())
    rows = dict(zip(index.paths, index.vectors, strict=True))
    found = [t for t in catalogue.tracks if str(catalogue.audio(t)) in rows]
    for track in catalogue.tracks:
        if track not in found:
            print(f"{track.id} is not indexed, so not on the map", file=sys.stderr)
    if not found:
        raise VibeError("none of these songs are indexed: run offbeat_api.catalogue index")
    dots = [Dot(t.title, t.artist, f"{t.energy} energy", list(t.genres)) for t in found]
    return dots, np.stack([rows[str(catalogue.audio(t))] for t in found]), "Energy"


def of_vectors(path: Path, split: str) -> tuple[list[Dot], np.ndarray, str]:
    songs = vibe_bench.load(path, split)
    common = [tag for tag, _ in Counter(t for s in songs.tags for t in sorted(s)).most_common()]
    dots = []
    for name, artist, tags in zip(songs.ids, songs.artists.tolist(), songs.tags, strict=True):
        ordered = sorted(tags, key=common.index)
        dots.append(Dot(name, artist, ordered[0], ordered))
    return dots, songs.vectors, "Most common mood"


PAGE = """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Vibe map</title>
<style>
:root{color-scheme:light dark;--page:#fff;--ink:#191919;--soft:#666;--line:#ddd;
--c0:#257de0;--c1:#f47230;--c2:#00b894;--c3:#a3a3a3}
@media(prefers-color-scheme:dark){:root{--page:#191919;--ink:#efefef;--soft:#9c9c9c;
--line:#3a3a3a;--c0:#338ced;--c1:#e76624;--c2:#00a888;--c3:#6f6f6f}}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:15px/1.45 system-ui,sans-serif}
main{max-width:1200px;margin:auto;padding:20px;display:grid;gap:12px 28px;
grid-template-columns:minmax(0,1fr) 290px}
header{grid-column:1/-1}h1{font-size:22px;margin:0}p{margin:4px 0;color:var(--soft)}
.row{display:flex;flex-wrap:wrap;gap:8px 18px;align-items:center;margin-top:10px}
.key{display:inline-flex;gap:6px;align-items:center}
.key i{width:11px;height:11px;border-radius:50%}
select{font:inherit;padding:4px 8px;max-width:200px}
svg{width:100%;aspect-ratio:1;max-height:calc(100vh - 190px);min-height:300px;display:block}
.dot{cursor:pointer;outline:none}.dot .hit{fill:transparent}
.dot .mark{stroke:var(--page);stroke-width:1.5}
.dot.off .mark{opacity:.15}.dot.near .mark{stroke:var(--ink);stroke-width:2}
.dot.on .mark,.dot:focus-visible .mark{stroke:var(--ink);stroke-width:3}
line{stroke:var(--soft);stroke-width:1.5}
#tip{position:fixed;pointer-events:none;background:var(--page);border:1px solid var(--line);
border-radius:6px;padding:6px 10px;box-shadow:0 2px 10px #0003;max-width:260px}
#tip small,li small{color:var(--soft);display:block}
aside h2{font-size:17px;margin:0;overflow-wrap:anywhere}aside ol{padding-left:20px}
li{margin:8px 0}li button{all:unset;cursor:pointer;text-decoration:underline;
overflow-wrap:anywhere}li button:focus-visible{outline:2px solid var(--c0)}
details{grid-column:1/-1}table{border-collapse:collapse;width:100%}
td,th{text-align:left;padding:4px 10px 4px 0;border-bottom:1px solid var(--line)}
@media(max-width:800px){main{grid-template-columns:minmax(0,1fr)}}
</style>
<main><header><h1>Vibe map</h1><p id="about"></p>
<div class="row"><span id="keys" class="row" style="margin:0"></span>
<label>Show <select id="pick"></select></label></div></header>
<svg id="map" viewBox="0 0 1000 1000" role="group" aria-label="Map of the songs"></svg>
<aside id="side" aria-live="polite"><p>Click a song to see the ones closest to it.</p></aside>
<details><summary>All songs as a table</summary><table id="all"></table></details></main>
<div id="tip" hidden></div>
<script>
const {songs, groups, coloured} = DATA;
const $ = (id) => document.getElementById(id);
const make = (tag, text) => Object.assign(document.createElement(tag), {textContent: text});
const shape = (tag, attrs) => {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const k in attrs) el.setAttribute(k, attrs[k]);
  return el;
};
const colour = (s) => `var(--c${groups.includes(s.group) ? groups.indexOf(s.group) : 3})`;
const about = (s) => [...new Set([s.group, ...s.tags])].join(", ");
$("about").textContent = `${songs.length} songs. The closer two dots are, the more alike the ` +
  `songs feel. Colour: ${coloured.toLowerCase()}.`;
const others = songs.some((s) => !groups.includes(s.group));
[...groups, ...(others ? ["other"] : [])].forEach((g, i) => {
  const key = make("span", "");
  key.className = "key";
  key.append(make("i", ""), g);
  key.firstChild.style.background = `var(--c${g === "other" && i === groups.length ? 3 : i})`;
  $("keys").append(key);
});
const links = $("map").appendChild(shape("g", {}));
const size = songs.length > 400 ? 6 : 9;
const dots = songs.map((s, i) => {
  const at = {cx: 30 + s.x * 940, cy: 30 + s.y * 940};
  const dot = $("map").appendChild(shape("g", {class: "dot", tabindex: 0, role: "button",
    "aria-label": `${s.title}, ${s.artist}`}));
  dot.append(shape("circle", {...at, r: size + 7, class: "hit"}),
    shape("circle", {...at, r: size, class: "mark", fill: colour(s)}));
  dot.onclick = () => choose(i);
  dot.onkeydown = (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(i); }
  };
  dot.onpointermove = (e) => {
    $("tip").replaceChildren(make("b", s.title), make("small", s.artist),
      make("small", about(s)));
    $("tip").hidden = false;
    $("tip").style.left = `${Math.min(e.clientX + 14, innerWidth - 270)}px`;
    $("tip").style.top = `${Math.min(e.clientY + 14, innerHeight - 90)}px`;
  };
  dot.onpointerleave = () => { $("tip").hidden = true; };
  return dot;
});
function choose(i) {
  const s = songs[i], spot = (n) => dots[n].lastChild;
  dots.forEach((d, n) => {
    d.classList.toggle("on", n === i);
    d.classList.toggle("near", s.near.some(([j]) => j === n));
  });
  links.replaceChildren(...s.near.map(([j]) => shape("line", {
    x1: spot(i).getAttribute("cx"), y1: spot(i).getAttribute("cy"),
    x2: spot(j).getAttribute("cx"), y2: spot(j).getAttribute("cy")})));
  const list = make("ol", "");
  for (const [j, close] of s.near) {
    const item = list.appendChild(make("li", ""));
    const button = item.appendChild(make("button", songs[j].title));
    button.onclick = () => choose(j);
    item.append(make("small", songs[j].artist), make("small", about(songs[j])),
      make("small", `closeness ${close.toFixed(2)}`));
  }
  $("side").replaceChildren(make("h2", s.title), make("p", s.artist), make("p", about(s)),
    make("b", "Closest songs"), list);
}
const tags = [...new Set(songs.flatMap((s) => [s.group, ...s.tags]))].sort();
$("pick").append(new Option("all songs", ""), ...tags.map((t) => new Option(t, t)));
$("pick").onchange = (e) => songs.forEach((s, i) => dots[i].classList.toggle("off",
  Boolean(e.target.value) && s.group !== e.target.value && !s.tags.includes(e.target.value)));
const head = $("all").insertRow();
["Song", "Artist", "Moods", "Closest"].forEach((h) => head.append(make("th", h)));
for (const s of songs) {
  const row = $("all").insertRow();
  for (const text of [s.title, s.artist, about(s), songs[s.near[0][0]].title])
    row.insertCell().textContent = text;
}
</script></html>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="offbeat_api.vibe_map", description="Map of songs")
    sub = parser.add_subparsers(dest="command", required=True)
    mine = sub.add_parser("catalogue", help="the SyncScout catalogue")
    mine.add_argument("folder", type=Path, nargs="?")
    other = sub.add_parser("vectors", help="a file of vibe_data.py")
    other.add_argument("file", type=Path)
    other.add_argument("--split", default="test", help="train, validation, test or all")
    for command in (mine, other):
        command.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "catalogue":
            dots, vectors, coloured = of_catalogue(args.folder)
        else:
            dots, vectors, coloured = of_vectors(args.file, args.split)
        out = args.out or storage_dir() / "vibe" / "map.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(page(dots, vectors, coloured), encoding="utf-8")
    except (VibeError, catalogues.CatalogueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps({"songs": len(dots), "open": str(out.resolve())}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
