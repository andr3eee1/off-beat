"""Base render pipeline: one 1080x1920 MP4 whose every cut lands on a downbeat.

The clip is a sequence of segments. Each segment shows one media item (photo or
video, cycled; a `Shot` starts a video partway in) and starts and ends on a
downbeat. Cut times are converted to frame indices relative to the clip start,
so rounding never accumulates drift: cut k is always at frame round((downbeat_k - start) * fps).
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

WIDTH = 1080
HEIGHT = 1920
FPS = 30
MIN_LEN = 7.0
MAX_LEN = 20.0
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


@dataclass
class ClipPlan:
    """Cut points (seconds in the track) and their frame indices in the clip."""

    cuts: list[float]
    fps: int = FPS
    frames: list[int] = field(init=False)

    def __post_init__(self) -> None:
        if len(self.cuts) < 2:
            raise ValueError("a clip needs at least two cut points")
        t0 = self.cuts[0]
        self.frames = [round((t - t0) * self.fps) for t in self.cuts]
        if any(b <= a for a, b in pairwise(self.frames)):
            raise ValueError("cut points must be increasing and at least one frame apart")

    @property
    def start(self) -> float:
        return self.cuts[0]

    @property
    def end(self) -> float:
        return self.cuts[-1]

    @property
    def total_frames(self) -> int:
        return self.frames[-1]

    @property
    def duration(self) -> float:
        return self.total_frames / self.fps

    @property
    def segment_frames(self) -> list[int]:
        return [b - a for a, b in pairwise(self.frames)]


def plan_cuts(
    downbeats: list[float],
    start: float | None = None,
    target_len: float = 12.0,
    bars_per_cut: int = 1,
    min_len: float = MIN_LEN,
    max_len: float = MAX_LEN,
    fps: int = FPS,
) -> ClipPlan:
    """Pick cut points from the downbeats.

    The clip starts on the downbeat nearest to `start` (first downbeat if None),
    cuts every `bars_per_cut` downbeats, and stops at the first cut that reaches
    `target_len` without going over `max_len`.
    """
    if bars_per_cut < 1:
        raise ValueError("bars_per_cut must be >= 1")
    bars = sorted(set(downbeats))
    if len(bars) < 2:
        raise ValueError("need at least two downbeats")

    if start is None:
        i0 = 0
    else:
        i0 = min(range(len(bars)), key=lambda i: abs(bars[i] - start))

    cuts = [bars[i0]]
    for t in bars[i0 + bars_per_cut :: bars_per_cut]:
        if t - cuts[0] > max_len:
            break
        cuts.append(t)
        if t - cuts[0] >= target_len:
            break

    length = cuts[-1] - cuts[0]
    if length < min_len:
        raise ValueError(
            f"only {length:.2f}s of downbeats from {cuts[0]:.2f}s, need at least {min_len}s"
        )
    return ClipPlan(cuts=cuts, fps=fps)


def is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTS


@dataclass(frozen=True)
class Shot:
    """One segment's media file; a video starts `offset` seconds into the file."""

    path: Path
    offset: float = 0.0


def as_shot(item: Path | str | Shot) -> Shot:
    """A plain path is a shot from the start of the file."""
    return item if isinstance(item, Shot) else Shot(Path(item))


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise RuntimeError("ffmpeg not found on PATH")
    return exe


def build_command(
    plan: ClipPlan,
    audio: Path,
    media: list[Path | Shot],
    out: Path,
    preset: str = "veryfast",
    overlay: str | None = None,
    threads: int | None = None,
) -> list[str]:
    """ffmpeg command that renders `plan` with `media` cycled over its segments.

    `overlay` is an optional filter chain (e.g. drawtext) applied to the
    concatenated video. Its frame counter `n` and time `t` start at the clip start.
    `threads` caps the filter and encoder threads, so several clips rendering at
    once share the CPU instead of each spawning one thread per core.
    """
    if not media:
        raise ValueError("need at least one photo or video")

    cmd = [_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y"]
    if threads:
        cmd += ["-filter_complex_threads", str(threads)]
    filters = []
    seg_frames = plan.segment_frames
    for i, n in enumerate(seg_frames):
        shot = as_shot(media[i % len(media)])
        path = shot.path
        fit = (
            f"[{i}:v]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={WIDTH}:{HEIGHT},setsar=1,"
        )
        if is_image(path):
            # decode and scale the photo once, then repeat that frame: looping the
            # input instead re-decodes and re-scales a full-size photo every frame
            cmd += ["-framerate", str(plan.fps), "-i", str(path)]
            filters.append(
                f"{fit}loop=loop={n - 1}:size=1:start=0,"
                f"setpts=N/({plan.fps}*TB),trim=end_frame={n}[v{i}]"
            )
        else:
            if shot.offset > 0:
                cmd += ["-ss", f"{shot.offset:.3f}"]
            cmd += ["-stream_loop", "-1", "-i", str(path)]
            filters.append(f"{fit}fps={plan.fps},trim=end_frame={n},setpts=PTS-STARTPTS[v{i}]")

    a = len(seg_frames)
    cmd += ["-ss", f"{plan.start:.3f}", "-t", f"{plan.duration:.3f}", "-i", str(audio)]

    concat_in = "".join(f"[v{i}]" for i in range(a))
    post = f"{overlay}," if overlay else ""
    filters.append(f"{concat_in}concat=n={a}:v=1:a=0,{post}format=yuv420p[v]")

    cmd += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[v]",
        "-map",
        f"{a}:a",
        "-frames:v",
        str(plan.total_frames),
        "-t",
        f"{plan.duration:.3f}",
        "-r",
        str(plan.fps),
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        "20",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
    ]
    if threads:
        cmd += ["-threads", str(threads)]
    cmd.append(str(out))
    return cmd


def render_clip(
    plan: ClipPlan,
    audio: Path,
    media: list[Path | Shot],
    out: Path,
    preset: str = "veryfast",
    overlay: str | None = None,
    threads: int | None = None,
) -> dict:
    """Render one clip and return a summary of what was written."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_command(
        plan, Path(audio), [as_shot(m) for m in media], out, preset, overlay, threads
    )
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip()}")
    return {
        "path": str(out),
        "start": plan.start,
        "end": plan.end,
        "duration_sec": round(plan.duration, 3),
        "cuts": plan.cuts,
    }
