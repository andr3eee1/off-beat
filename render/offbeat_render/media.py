"""Which photo or video each segment of each clip in a batch shows.

Cycling the uploads in order means a clip of ~6 segments only ever shows the
first ~6 files, and every clip opens on the same footage. Instead each segment
takes the file used least so far across the whole batch, ties broken at random,
so every upload appears somewhere once the batch has enough segments.

The randomness is seeded with the clip name, so a re-render of the same job
gives the same clips. Templates have preferences: photo_dump shows photos,
behind_the_scenes alternates video and photo (video first), the rest mix both.
Videos start at a random point that leaves room for the whole segment, so the
same video in two segments does not repeat its opening.
"""

from __future__ import annotations

import random
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

from offbeat_render.pipeline import FPS, Shot, is_image

PHOTOS_FIRST = {"photo_dump"}
VIDEO_THEN_PHOTO = {"behind_the_scenes"}


def probe_duration(path: Path) -> float | None:
    """Length of a video file in seconds, or None if ffprobe cannot tell."""
    exe = shutil.which("ffprobe")
    if exe is None:
        return None
    cmd = [exe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    try:
        value = float(proc.stdout.strip())
    except ValueError:
        return None
    return value if value > 0 else None


def _pool(
    template: str, k: int, photos: list[Path], videos: list[Path], rng: random.Random
) -> list[Path]:
    """Files segment `k` of a `template` clip may show, in the template's preference.

    Mixed templates pick photo or video at random, weighted by how many of each
    were uploaded, so every clip mixes both instead of the least-used kind winning.
    """
    if template in PHOTOS_FIRST:
        return photos or videos
    if template in VIDEO_THEN_PHOTO:
        first, second = (videos, photos) if k % 2 == 0 else (photos, videos)
        return first or second
    if not photos or not videos:
        return photos or videos
    return photos if rng.random() < len(photos) / (len(photos) + len(videos)) else videos


def pick_shots(
    clips: Sequence[tuple[str, str, Sequence[int]]],
    media: Sequence[Path],
    durations: dict[Path, float | None] | None = None,
    fps: int = FPS,
) -> dict[str, list[Shot]]:
    """One shot per segment for each (name, template, segment_frames) clip, by name.

    Clips pick in the order given; usage counts carry over from clip to clip.
    """
    media = [Path(m) for m in media]
    if not media:
        return {}
    durations = durations or {}
    photos = [m for m in media if is_image(m)]
    videos = [m for m in media if not is_image(m)]
    used = dict.fromkeys(media, 0)
    openers: set[Path] = set()
    picked: dict[str, list[Shot]] = {}
    for name, template, seg_frames in clips:
        rng = random.Random(name)
        shots: list[Shot] = []
        for k, frames in enumerate(seg_frames):
            pool = _pool(template, k, photos, videos, rng)
            in_clip = {s.path for s in shots}
            prev = shots[-1].path if shots else None
            fresh = [m for m in pool if m not in in_clip] or [m for m in pool if m != prev] or pool
            if k == 0:
                # every clip opens on different footage while there is enough
                fresh = [m for m in fresh if m not in openers] or fresh
            least = min(used[m] for m in fresh)
            path = rng.choice([m for m in fresh if used[m] == least])
            used[path] += 1
            if k == 0:
                openers.add(path)
            offset = 0.0
            length = durations.get(path)
            if not is_image(path) and length:
                room = length - frames / fps
                offset = round(rng.uniform(0.0, room), 3) if room > 0 else 0.0
            shots.append(Shot(path, offset))
        picked[name] = shots
    return picked
