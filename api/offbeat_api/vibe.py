"""Vibe search: rank a catalogue of tracks by a text description or another song.

CLAP is a pretrained contrastive model that puts audio and text in the same
space: things that sound alike, or match a description, land close together.
Each track becomes one vector (the mean over a few windows spread across the
song), and a search is the cosine similarity between the query and every track.

    uv run --extra vibe python -m offbeat_api.vibe index path/to/tracks
    uv run --extra vibe python -m offbeat_api.vibe search --text "warm late night drive"
    uv run --extra vibe python -m offbeat_api.vibe search --song track.mp3

torch and transformers are only in the `vibe` extra, so the live demo install
stays light. The model is downloaded on first use. Needs ffmpeg.

Scores only make sense as a ranking within one search. Text scores are always
much lower than song scores, so never compare the two or show them as percentages.

Settings (env):
- OFFBEAT_VIBE_MODEL: CLAP model id on Hugging Face.
- OFFBEAT_VIBE_HEAD: a head.npz from vibe_train.py to put on top of CLAP. Index again after
  changing it. Off by default, see #173; only for non-commercial use, like its songs.
- STORAGE_DIR: the index is saved under `vibe/` in it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

from .pipeline import storage_dir

# laion/larger_clap_music looks like the better fit, but its text scores came out
# around zero for every track with transformers 5.27, so text search was random.
DEFAULT_MODEL = "laion/clap-htsat-unfused"
SR = 48000  # what CLAP was trained on
HEAD = "+head:"  # between the names of CLAP and of a head
WINDOW_SEC = 10
WINDOWS = 6
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".ogg"}


class VibeError(RuntimeError):
    pass


class Embedder(Protocol):
    name: str

    def audio(self, windows: list[np.ndarray]) -> np.ndarray: ...

    def text(self, text: str) -> np.ndarray: ...


def clap_name() -> str:
    return os.environ.get("OFFBEAT_VIBE_MODEL") or DEFAULT_MODEL


def model_name() -> str:
    """What an index made now is made with: CLAP, and the head if there is one."""
    path = os.environ.get("OFFBEAT_VIBE_HEAD")
    return f"{clap_name()}{HEAD}{head_id(Path(path))}" if path else clap_name()


def index_path() -> Path:
    return storage_dir() / "vibe" / "index.npz"


# -- audio -------------------------------------------------------------------


def load_audio(path: Path) -> np.ndarray:
    """Decode any audio file to 48 kHz mono float32."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise VibeError("ffmpeg not found on PATH")
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-i", str(path), "-vn"]
    cmd += ["-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        message = proc.stderr.decode(errors="replace").strip().splitlines()
        raise VibeError(f"cannot read {path.name}: {message[-1] if message else 'ffmpeg failed'}")
    samples = np.frombuffer(proc.stdout, dtype="<f4")
    if not len(samples):
        raise VibeError(f"cannot read {path.name}: no audio in it")
    return samples


def split_windows(y: np.ndarray, count: int = WINDOWS) -> list[np.ndarray]:
    """Up to `count` windows of WINDOW_SEC spread evenly over the whole track."""
    size = WINDOW_SEC * SR
    if len(y) <= size:
        return [y]
    count = min(count, int(np.ceil(len(y) / size)))
    starts = np.linspace(0, len(y) - size, count).astype(int)
    return [y[s : s + size] for s in starts]


def unit(v: np.ndarray) -> np.ndarray:
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-8)


def embed_track(path: Path, embedder: Embedder) -> np.ndarray:
    """One unit vector for the whole track."""
    vectors = embedder.audio(split_windows(load_audio(path)))
    return unit(unit(vectors).mean(axis=0)).astype(np.float32)


class ClapEmbedder:
    """The real model. Uses the GPU when the installed torch supports it."""

    def __init__(self, name: str | None = None) -> None:
        try:
            import torch
            from transformers import ClapModel, ClapProcessor
        except ImportError as e:
            raise VibeError("vibe search needs its extra: uv sync --extra vibe") from e
        self.name = name or clap_name()
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.processor = ClapProcessor.from_pretrained(self.name)
        self.model = ClapModel.from_pretrained(self.name).to(self.device).eval()

    def _run(self, method, inputs) -> np.ndarray:
        with self.torch.inference_mode():
            out = method(**inputs.to(self.device))
        # transformers 5 wraps the projected vectors in an output object
        out = getattr(out, "pooler_output", out)
        return out.float().cpu().numpy()

    def audio(self, windows: list[np.ndarray]) -> np.ndarray:
        inputs = self.processor.feature_extractor(windows, sampling_rate=SR, return_tensors="pt")
        return self._run(self.model.get_audio_features, inputs)

    def text(self, text: str) -> np.ndarray:
        inputs = self.processor.tokenizer([text], truncation=True, return_tensors="pt")
        return self._run(self.model.get_text_features, inputs)[0]


# -- our own head over CLAP ----------------------------------------------------


class Head:
    """Layers over CLAP's vectors, trained by vibe_train.py. Plain numpy, so using it needs
    nothing more than CLAP does."""

    def __init__(self, layers: list[tuple[np.ndarray, np.ndarray]]) -> None:
        self.layers = layers

    def __call__(self, vectors: np.ndarray) -> np.ndarray:
        x = unit(np.asarray(vectors, dtype=np.float32))
        for i, (weights, bias) in enumerate(self.layers):
            x = (np.maximum(x, 0) if i else x) @ weights + bias
        return unit(x)

    def save(self, path: Path, model: str) -> None:
        arrays = {
            f"{k}{i}": a
            for i, pair in enumerate(self.layers)
            for k, a in zip("wb", pair, strict=True)
        }
        with open(path, "wb") as f:
            np.savez(f, model=np.array(model), **arrays)

    @classmethod
    def load(cls, path: Path, model: str) -> Head:
        try:
            with np.load(path, allow_pickle=False) as data:
                made_for = str(data["model"])
                count = (len(data.files) - 1) // 2
                layers = [(data[f"w{i}"], data[f"b{i}"]) for i in range(count)]
        except (OSError, ValueError, KeyError) as e:
            raise VibeError(f"cannot read the vibe head {path}: {e}") from None
        if made_for != model or not layers:
            raise VibeError(f"{path} was trained for {made_for}, not for {model}")
        return cls(layers)


def head_id(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    except OSError as e:
        raise VibeError(f"cannot read the vibe head {path}: {e}") from None


class HeadEmbedder:
    """CLAP with a head on top."""

    def __init__(self, clap: Embedder, head: Head, name: str) -> None:
        self.clap, self.head, self.name = clap, head, name

    def audio(self, windows: list[np.ndarray]) -> np.ndarray:
        return self.head(self.clap.audio(windows))

    def text(self, text: str) -> np.ndarray:
        return self.head(self.clap.text(text)[None])[0]


def open_embedder(name: str, make_clap: Callable[[str], Embedder] = ClapEmbedder) -> Embedder:
    """The model with a name from `model_name`, such as the one an index was made with."""
    clap, _, wanted = name.partition(HEAD)
    if not wanted:
        return make_clap(clap)
    path = Path(os.environ.get("OFFBEAT_VIBE_HEAD") or "")
    if not path.is_file() or head_id(path) != wanted:
        raise VibeError("OFFBEAT_VIBE_HEAD is not the head of this index: index the songs again")
    return HeadEmbedder(make_clap(clap), Head.load(path, clap), name)


# -- index -------------------------------------------------------------------


@dataclass
class Index:
    """Track vectors, one row per path. `stamps` tell when a file has changed."""

    model: str
    paths: list[str]
    stamps: list[str]
    vectors: np.ndarray

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "wb") as f:
            np.savez(
                f,
                model=np.array(self.model),
                paths=np.array(self.paths, dtype=str),
                stamps=np.array(self.stamps, dtype=str),
                vectors=self.vectors,
            )
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> Index:
        if not path.is_file():
            raise VibeError(f"no index at {path}: run the index command first")
        with np.load(path, allow_pickle=False) as data:
            return cls(
                model=str(data["model"]),
                paths=data["paths"].tolist(),
                stamps=data["stamps"].tolist(),
                vectors=data["vectors"],
            )

    def search(self, query: np.ndarray, top: int = 5, skip: str | None = None) -> list[dict]:
        """Best matches first; `skip` leaves one path out (the query song itself)."""
        scores = self.vectors @ unit(query)
        results = []
        for i in np.argsort(-scores, kind="stable"):
            if self.paths[i] == skip:
                continue
            track = Path(self.paths[i])
            results.append(
                {"track": track.stem, "path": str(track), "score": round(float(scores[i]), 4)}
            )
        return results[: max(0, top)]


def stamp(path: Path) -> str:
    s = path.stat()
    return f"{s.st_size}-{s.st_mtime_ns}"


def build_index(
    folder: Path, embedder: Embedder, previous: Index | None = None
) -> tuple[Index, list[str]]:
    """Index every track in `folder`; see `index_files`."""
    folder = Path(folder).resolve()
    if not folder.is_dir():
        raise VibeError(f"not a folder: {folder}")
    files = sorted(p for p in folder.rglob("*") if p.suffix.lower() in AUDIO_EXTS)
    if not files:
        raise VibeError(f"no usable tracks in {folder}")
    return index_files(files, embedder, previous)


def index_files(
    files: list[Path], embedder: Embedder, previous: Index | None = None
) -> tuple[Index, list[str]]:
    """Index these tracks; return the index with the errors for unreadable files.

    Unchanged files keep their vector from `previous`, if the same model made it.
    """
    known = {}
    if previous and previous.model == embedder.name:
        keys = zip(previous.paths, previous.stamps, strict=True)
        known = dict(zip(keys, previous.vectors, strict=True))

    paths, stamps, vectors, errors = [], [], [], []
    for path in files:
        key = (str(path), stamp(path))
        vector = known.get(key)
        if vector is None:
            try:
                vector = embed_track(path, embedder)
            except VibeError as e:
                errors.append(str(e))
                continue
        paths.append(key[0])
        stamps.append(key[1])
        vectors.append(vector)
    if not vectors:
        raise VibeError("; ".join(["no usable tracks", *errors]))
    return Index(embedder.name, paths, stamps, np.stack(vectors)), errors


# -- command line ------------------------------------------------------------


def main(argv: list[str] | None = None, make_embedder=open_embedder) -> int:
    parser = argparse.ArgumentParser(prog="offbeat_api.vibe", description="Search tracks by vibe")
    sub = parser.add_subparsers(dest="command", required=True)
    p_index = sub.add_parser("index", help="embed every track in a folder")
    p_index.add_argument("folder", type=Path)
    p_search = sub.add_parser("search", help="rank the indexed tracks")
    query = p_search.add_mutually_exclusive_group(required=True)
    query.add_argument("--text", help="a description, in English")
    query.add_argument("--song", type=Path, help="find tracks that feel like this one")
    p_search.add_argument("--top", type=int, default=5)
    args = parser.parse_args(argv)

    try:
        if args.command == "index":
            previous = Index.load(index_path()) if index_path().is_file() else None
            index, errors = build_index(args.folder, make_embedder(model_name()), previous)
            index.save(index_path())
            result = {"tracks": len(index.paths), "index": str(index_path()), "errors": errors}
        else:
            index = Index.load(index_path())
            # the query has to come from the model that made the index
            embedder = make_embedder(index.model)
            if args.text is not None:
                found = index.search(embedder.text(args.text), args.top)
            else:
                song = args.song.resolve()
                found = index.search(embed_track(song, embedder), args.top, skip=str(song))
            result = {"results": found}
    except VibeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
