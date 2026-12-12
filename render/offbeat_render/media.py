"""Which photo or video each segment of each clip in a batch shows.

Cycling the uploads in order means a clip of ~6 segments only ever shows the
first ~6 files, and every clip opens on the same footage. Instead each segment
takes the file used least so far across the whole batch, ties broken at random,
so every upload appears somewhere once the batch has enough segments.

The randomness is seeded with the clip name, so a re-render of the same job
gives the same clips. photo_dump shows photos; every other clip shows videos
and ends on one photo (its last segment), so photos never interrupt footage.
Without videos, photos fill every segment.
Videos start at a random point that leaves room for the whole segment, so the
same video in two segments does not repeat its opening.

Music video footage stays in sync with the song. A video whose sound was found
in the track (`sync`: song time of its second 0, see sync.py) is the first
choice for any segment it covers, and then plays exactly that moment, so the
singer's lips match the vocals. When the same synced video would show twice in
a row, other allowed footage takes the segment in between, so the cut shows.
A video of the artist (every video not tagged `other`) is never shown out of
its own timeframe while someone sings: outside its timeframe it only fills
segments no lyric overlaps. Videos of someone else go anywhere. A segment with
nothing allowed falls back to the old choice.

Footage of a video placed in the song that does not play at the song's own
moment comes only from the parts of the video that hold a chorus, drop or the
hook (`Placement.hot`), so a calm verse never shows over a drop. If no such
part fits, the segment plays the song's own moment instead.

Videos longer than `LONG_VIDEO` are split into their scenes (camera cuts, see
people.py). A segment that does not have to play in sync takes footage from
inside one scene, the scene used least so far and never the one the last
segment showed. Every cut in a clip shows a new picture: when a segment would
continue the last one's scene with the same framing (one synced video playing
on), it is reframed instead: a close-up, the full frame, or the lead.

Wide videos are cut like a multi-camera edit (see people.py for who is where).
While someone sings, the segment is cropped on the largest face, the lead. In
between, each template cycles through its own `LAYOUTS`: a crop on another
person than the last shot showed, the whole frame on a blurred background, or a
three-way split of the people on stage. A crop is only ever on a person seen
clearly through the segment (no cut, flash or flicker); otherwise the shot shows
the whole frame, or the middle crop when the last shot already showed it whole.
Videos without people info keep the centre crop.
"""

from __future__ import annotations

import random
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from offbeat_render.people import People
from offbeat_render.pipeline import FILL, FILL_FACE, FIT, FPS, SPLIT, Focus, Shot, _zoom, is_image

PHOTOS_FIRST = {"photo_dump"}
FIT_SLACK = 0.05  # seconds a synced video may fall short at the end of a segment
PERSON = "person"  # fill, cropped on someone other than the last shot showed
# what a template's wide-video segments show when nobody sings, in turn
LAYOUTS = {
    "pov_lyrics": [PERSON, FIT],
    "karaoke": [FIT, PERSON],
    "drop_transition": [PERSON, SPLIT, PERSON, FIT],
    "behind_the_scenes": [PERSON, FIT, PERSON, SPLIT],
    "base": [SPLIT, PERSON, FIT, PERSON],
}
DEFAULT_LAYOUTS = [PERSON, FIT]
SPLIT_ASPECT = 1.69  # a split strip needs a frame about this wide
OTHER_SPOT = 0.12  # a person this far (share of the width) from the last focus is someone else
LONG_VIDEO = 10.0  # seconds; longer videos are split into their scenes
CLOSE_UP = 1.4  # a close-up zooms in this much more than the usual crop on a face
MAX_CLOSE_UP = 2.0


@dataclass
class Placement:
    """What is known about where the uploads may go in the song.

    `sync`: song time at which second 0 of a video plays, for videos found in the track.
    `others`: videos tagged as showing someone other than the artist.
    `vocals`: (start, end) song times in which someone sings.
    """

    sync: dict[Path, float] = field(default_factory=dict)
    others: set[Path] = field(default_factory=set)
    vocals: list[tuple[float, float]] = field(default_factory=list)
    people: dict[Path, People] = field(default_factory=dict)
    hot: list[tuple[float, float]] = field(default_factory=list)  # chorus, drop, hook (song time)

    def hot_parts(self, path: Path, length: float) -> list[tuple[float, float]] | None:
        """Video-time ranges of a synced `path` that hold a chorus, drop or the hook.

        None when the video is not placed in the song or the song has no such part.
        """
        at = self.sync.get(path)
        if at is None or not self.hot:
            return None
        parts = [(max(0.0, h0 - at), min(length, h1 - at)) for h0, h1 in self.hot]
        return sorted((a, b) for a, b in parts if b > a)

    def sung(self, a: float, b: float) -> bool:
        return any(v0 < b and v1 > a for v0, v1 in self.vocals)

    def fits(self, path: Path, a: float, b: float, length: float | None) -> bool:
        """`path` holds the song from `a` to `b` at its own moment."""
        at = self.sync.get(path)
        if at is None or length is None:
            return False
        return a - at >= 0 and b - at <= length + FIT_SLACK


def _focus(f) -> Focus:
    return Focus(f.x, f.y, f.size)


def frame_shot(
    path: Path,
    offset: float,
    seconds: float,
    people: People,
    want: str,
    sung: bool,
    last: Focus | None,
    rng: random.Random,
) -> Shot:
    """Layout and focus for a segment of a wide video, from who is in it at that moment."""
    faces = people.at(offset, offset + seconds)
    if not faces:
        return Shot(path, offset, FIT)
    if sung:
        return Shot(path, offset, FILL, (_focus(faces[0]),))
    if want == SPLIT and len(faces) >= 2 and people.aspect >= SPLIT_ASPECT:
        return Shot(path, offset, SPLIT, tuple(_focus(f) for f in faces[:3]))
    if want == FIT:
        return Shot(path, offset, FIT)
    # someone else than the last shot showed, the band before the lead
    others = [f for f in faces if last is None or abs(f.x - last.x) > OTHER_SPOT]
    pick = rng.choice(others[1:] or others or faces)
    return Shot(path, offset, FILL, (_focus(pick),))


def close_up(f: Focus) -> Focus:
    """The same face, zoomed in further."""
    zoom = min(MAX_CLOSE_UP, _zoom(f.size, FILL_FACE) * CLOSE_UP)
    return Focus(f.x, f.y, f.size, round(zoom, 3))


def same_picture(a: Shot, b: Shot) -> bool:
    """Two shots of one video that would look alike back to back."""
    if a.layout != b.layout or len(a.focus) != len(b.focus):
        return False
    pairs = zip(a.focus, b.focus, strict=True)
    return all(abs(f.x - g.x) <= OTHER_SPOT and f.zoom == g.zoom for f, g in pairs)


def reframe(shot: Shot, people: People, seconds: float) -> Shot:
    """A different framing of `shot`, so a cut inside one continuous scene still shows."""
    faces = people.at(shot.offset, shot.offset + seconds)
    lead = (_focus(faces[0]),) if faces else ()
    if shot.layout == SPLIT:
        return replace(shot, layout=FIT, focus=())
    if shot.layout == FIT:
        return replace(shot, layout=FILL, focus=lead)
    focus = shot.focus[:1] or lead
    if focus:
        return replace(shot, focus=(close_up(focus[0]),))
    # nobody to zoom in on: the whole frame if there is more than the crop
    return replace(shot, layout=FIT) if people.wide else shot


def overlap(
    ranges: list[tuple[float, float]], allowed: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    """The parts of `ranges` inside `allowed`."""
    out = []
    for a, b in ranges:
        for c, d in allowed:
            lo, hi = max(a, c), min(b, d)
            if hi > lo:
                out.append((lo, hi))
    return out


def scene_offset(
    path: Path,
    ranges: list[tuple[float, float]],
    seconds: float,
    avoid: tuple[float, float] | None,
    used: dict[tuple, int],
    rng: random.Random,
) -> float | None:
    """Start of `seconds` of footage inside one of `ranges`, least used first.

    A range inside `avoid` (the scene the last segment showed) is not taken.
    """
    scenes = [
        s
        for s in ranges
        if s[1] - s[0] >= seconds and not (avoid and avoid[0] <= s[0] and s[1] <= avoid[1])
    ]
    if not scenes:
        return None
    least = min(used.get((path, s), 0) for s in scenes)
    s0, s1 = rng.choice([s for s in scenes if used.get((path, s), 0) == least])
    used[(path, (s0, s1))] = least + 1
    return round(rng.uniform(s0, s1 - seconds), 3)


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
    template: str, k: int, segments: int, photos: list[Path], videos: list[Path]
) -> list[Path]:
    """Files segment `k` of `segments` in a `template` clip may show.

    photo_dump shows photos. The other templates show videos, except that a clip
    of two or more segments ends on a photo.
    """
    if template in PHOTOS_FIRST:
        return photos or videos
    if photos and segments > 1 and k == segments - 1:
        return photos
    return videos or photos


def pick_shots(
    clips: Sequence[tuple],
    media: Sequence[Path],
    durations: dict[Path, float | None] | None = None,
    fps: int = FPS,
    placement: Placement | None = None,
) -> dict[str, list[Shot]]:
    """One shot per segment for each (name, template, segment_frames[, start]) clip, by name.

    `start` is the clip's start in the song; without it (or without `placement`)
    no video is placed in sync. Clips pick in the order given; usage counts carry
    over from clip to clip.
    """
    media = [Path(m) for m in media]
    if not media:
        return {}
    durations = durations or {}
    place = placement or Placement()
    photos = [m for m in media if is_image(m)]
    videos = [m for m in media if not is_image(m)]
    used = dict.fromkeys(media, 0)
    scenes_used: dict[tuple, int] = {}
    openers: set[Path] = set()
    picked: dict[str, list[Shot]] = {}
    for name, template, seg_frames, *rest in clips:
        start = rest[0] if rest else None
        rng = random.Random(name)
        shots: list[Shot] = []
        frame = 0
        styles = LAYOUTS.get(template, DEFAULT_LAYOUTS)
        free_k = 0  # wide-video segments nobody sings in, so far
        for k, frames in enumerate(seg_frames):
            pool = _pool(template, k, len(seg_frames), photos, videos)
            prev = shots[-1].path if shots else None
            in_time: list[Path] = []
            sung = False
            if start is not None:
                a = start + frame / fps
                b = a + frames / fps
                in_time = [m for m in pool if place.fits(m, a, b, durations.get(m))]
                free = pool
                sung = place.sung(a, b)
                if sung:
                    # the artist out of sync while someone sings looks wrong
                    free = [m for m in pool if is_image(m) or m in place.others]
                if in_time and all(m == prev for m in in_time):
                    # the same synced video again would hide the cut: show other
                    # allowed footage for one segment if there is any
                    other = [m for m in free if m != prev and m not in in_time]
                    in_time = [] if other else in_time
                    free = other or free
                pool = in_time or free or pool
            frame += frames
            in_clip = {s.path for s in shots}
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
            seconds = frames / fps
            length = durations.get(path)
            people = None if is_image(path) else place.people.get(path)
            prior = shots[-1] if shots and shots[-1].path == path else None
            if path in in_time:
                offset = round(a - place.sync[path], 3)
            elif not is_image(path) and length:
                ranges = [(0.0, length)]
                split = people is not None and length > LONG_VIDEO
                if split:
                    ranges = people.scenes(length)
                hot = place.hot_parts(path, length)
                if hot is not None:
                    ranges = overlap(ranges, hot)
                avoid = people.scene(prior.offset) if prior and people else None
                found = None
                if split or hot is not None:
                    found = scene_offset(path, ranges, seconds, avoid, scenes_used, rng)
                now = a - place.sync[path] if start is not None and path in place.sync else None
                room = length - seconds
                if found is not None:
                    offset = found
                elif hot is not None and now is not None and 0.0 <= now <= room:
                    offset = round(now, 3)  # no chorus or drop fits: the song's own moment
                else:
                    offset = round(rng.uniform(0.0, room), 3) if room > 0 else 0.0
            if people is None:
                shots.append(Shot(path, offset))
                continue
            shot = Shot(path, offset)
            if people.wide:
                want = PERSON if sung else styles[free_k % len(styles)]
                free_k += 0 if sung else 1
                last = shots[-1].focus[0] if shots and shots[-1].focus else None
                shot = frame_shot(path, offset, seconds, people, want, sung, last, rng)
            if shot.layout == FIT and shots and shots[-1].layout == FIT:
                # nobody clear twice in a row (a light show, a crowd): the middle
                # crop in between, so the clip does not sit on one layout
                shot = replace(shot, layout=FILL)
            if prior is not None and same_picture(shot, prior):
                lo, hi = sorted((prior.offset, offset + seconds))
                if people.steady(lo, hi):
                    shot = reframe(shot, people, seconds)
            shots.append(shot)
        picked[name] = shots
    return picked
