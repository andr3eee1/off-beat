"""Train a small head on top of CLAP, so songs with the same mood come closer (#173).

    uv run --extra vibe python -m offbeat_api.vibe_train ../storage/vibe/jamendo/clap.npz

CLAP stays as it is: the head only turns its 512 numbers into 128, and trains on the vectors
that vibe_data.py saved. It goes over the text vectors too, so a song can still be found by a
description. A linear head and one with a hidden layer are tried; the validation songs choose,
and the test songs are only looked at once, for the numbers printed at the end.

Writes `head.npz` next to the vectors. `OFFBEAT_VIBE_HEAD` makes vibe.py use it. It is not the
default: trained on 518 songs it finds songs by mood words better than CLAP, but is not clearly
better from song to song (#173).

The songs are for non-commercial research only, and so is the head.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from . import vibe_bench
from .vibe import ClapEmbedder, Head, VibeError, unit

SIZE = 128
HIDDEN = (0, 256)  # 0 is a plain linear head
STEPS = 1500
CHECK_EVERY = 50
PATIENCE = 8  # checks without a better one
BATCH = 256
TEMPERATURE = 0.1
TEXT_SHARE = 0.5  # of the loss
SEED = 0


def describe(tag: str) -> str:
    return f"{tag} music"


# -- text search ---------------------------------------------------------------------------


def text_scores(songs: vibe_bench.Songs, names: list[str], words: np.ndarray) -> np.ndarray:
    """Average precision of finding the songs of each tag by its description. NaN if none."""
    closeness = unit(words) @ songs.vectors.T
    found = np.full(len(names), np.nan)
    for i, name in enumerate(names):
        right = np.array([name in tags for tags in songs.tags])
        if right.any():
            hits = right[np.argsort(-closeness[i], kind="stable")]
            found[i] = (np.cumsum(hits) / np.arange(1, len(hits) + 1))[hits].mean()
    return found


def measure(path: Path, split: str, head: Head | None, names: list[str], words) -> dict:
    """Song and text search on one split, for CLAP (no head) or for a head."""
    songs = vibe_bench.load(path, split, head)
    shared = vibe_bench.shared_tags(songs)
    asked = shared.max(axis=1) > 0
    return {
        "songs": vibe_bench.per_song(songs.vectors, shared)[asked],
        "artists": songs.artists[asked],
        "text": text_scores(songs, names, head(words) if head else words),
    }


# -- training ------------------------------------------------------------------------------


def train(path: Path, hidden: int, names: list[str], words: np.ndarray) -> tuple[Head, float]:
    """The head that does best on the validation songs, and its score there."""
    import torch
    from torch.nn import functional as f

    torch.manual_seed(SEED)
    with np.load(path, allow_pickle=False) as data:
        rows = (data["splits"] == "train") & (data["tags"] != "")
        x = torch.tensor(unit(data["vectors"][rows].astype(np.float32)))
        tags = [set(t.split("|")) for t in data["tags"][rows]]
        artist = torch.tensor(np.unique(data["artists"][rows], return_inverse=True)[1])
        song = torch.tensor(np.unique(data["ids"][rows], return_inverse=True)[1])
    has = torch.tensor([[float(n in t) for n in names] for t in tags])
    used = has.sum(dim=0) > 0  # other tags only exist in the other splits
    rare = torch.log(len(has) / has.sum(dim=0).clamp(min=1)) * used
    w = torch.tensor(unit(words.astype(np.float32)))

    sizes = [x.shape[1], *([hidden] if hidden else []), SIZE]
    layers: list = [torch.nn.Dropout(0.1)]
    for i, (a, b) in enumerate(zip(sizes, sizes[1:], strict=False)):
        layers += [torch.nn.ReLU(), torch.nn.Dropout(0.3)] if i else []
        layers.append(torch.nn.Linear(a, b))
    net = torch.nn.Sequential(*layers)
    optimiser = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-2)

    def head() -> Head:
        linear = [m for m in net if isinstance(m, torch.nn.Linear)]
        return Head(
            [(m.weight.detach().numpy().T.copy(), m.bias.detach().numpy().copy()) for m in linear]
        )

    best, best_score, waited = head(), -1.0, 0
    for step in range(1, STEPS + 1):
        net.train()
        pick = torch.randperm(len(x))[:BATCH]
        out, text = f.normalize(net(x[pick]), dim=1), f.normalize(net(w), dim=1)

        same_song = song[pick][:, None] == song[pick][None]
        weight = (has[pick] * rare) @ has[pick].T
        total = (has[pick] * rare).sum(dim=1)
        weight = weight / (total[:, None] + total[None] - weight).clamp(min=1e-6)
        weight[same_song] = 1.0
        # the same artist with other moods: neither close nor far is right
        skip = (artist[pick][:, None] == artist[pick][None]) & (weight == 0)
        skip |= torch.eye(len(pick), dtype=torch.bool)
        weight = weight.masked_fill(skip, 0.0)
        near = (out @ out.T / TEMPERATURE).masked_fill(skip, -1e9)
        near = near.log_softmax(dim=1)
        loss = -(weight * near).sum(dim=1) / weight.sum(dim=1).clamp(min=1e-6)
        loss = loss[weight.sum(dim=1) > 0].mean()

        told = (out @ text.T / TEMPERATURE).masked_fill(~used, -1e9)
        of_song = has[pick] * rare
        by_song = -(of_song * told.log_softmax(dim=1)).sum(dim=1) / of_song.sum(dim=1).clamp(1e-6)
        of_tag = has[pick].T
        by_tag = -(of_tag * told.T.log_softmax(dim=1)).sum(dim=1) / of_tag.sum(dim=1).clamp(1)
        by_tag = by_tag[of_tag.sum(dim=1) > 0]
        loss = loss + TEXT_SHARE * (by_song.mean() + by_tag.mean())

        optimiser.zero_grad()
        loss.backward()
        optimiser.step()
        if step % CHECK_EVERY:
            continue
        net.eval()
        now = measure(path, "validation", head(), names, words)
        score = float(now["songs"][:, 1].mean() + np.nanmean(now["text"]))
        if score > best_score:
            best, best_score, waited = head(), score, 0
        else:
            waited += 1
        if waited == PATIENCE:
            break
    return best, best_score


def compare(path: Path, split: str, head: Head, names: list[str], words: np.ndarray) -> dict:
    clap = measure(path, split, None, names, words)
    ours = measure(path, split, head, names, words)
    known = ~np.isnan(clap["text"])
    gain = ours["text"][known] - clap["text"][known]
    drawn = np.random.default_rng(0).integers(len(gain), size=(1000, len(gain)))
    low, high = np.percentile(gain[drawn].mean(axis=1), [2.5, 97.5])
    artists = clap["artists"]
    return {
        "clap": vibe_bench.summary(clap["songs"], artists),
        "head": vibe_bench.summary(ours["songs"], artists),
        "better_by": vibe_bench.summary(ours["songs"] - clap["songs"], artists),
        "text_average_precision": {
            "tags": int(known.sum()),
            "clap": round(float(clap["text"][known].mean()), 4),
            "head": round(float(ours["text"][known].mean()), 4),
            "better_by": {
                "mean": round(float(gain.mean()), 4),
                "margin": round(float(high - low) / 2, 4),
            },
        },
    }


def main(argv: list[str] | None = None, make_embedder=ClapEmbedder) -> int:
    parser = argparse.ArgumentParser(prog="offbeat_api.vibe_train", description="Train a head")
    parser.add_argument("vectors", type=Path)
    args = parser.parse_args(argv)
    try:
        names = sorted(set().union(*vibe_bench.load(args.vectors, "all").tags))
        with np.load(args.vectors, allow_pickle=False) as data:
            model = str(data["model"])
        # the test songs only have numbers if the splits are there: say so before training
        for split in ("train", "validation", "test"):
            vibe_bench.load(args.vectors, split)
        embedder = make_embedder(model)
        words = np.stack([embedder.text(describe(n)) for n in names])
        tried = {}
        for hidden in HIDDEN:
            tried[hidden] = train(args.vectors, hidden, names, words)
            print(f"hidden {hidden}: {tried[hidden][1]:.4f} on validation", file=sys.stderr)
        hidden = max(tried, key=lambda h: tried[h][1])
        head = tried[hidden][0]
        out = args.vectors.with_name("head.npz")
        head.save(out, model)
        result = {"file": str(out), "hidden": hidden}
        for split in ("validation", "test"):
            result[split] = compare(args.vectors, split, head, names, words)
    except VibeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
