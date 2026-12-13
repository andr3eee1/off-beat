"""Which footage each segment of each clip in a job shows.

Two questions per segment, in this order:

**When.** Which upload, and from which second of it.
- A video placed in the song (`Take.sync`) that holds the segment's moment
  plays exactly that moment, so the singer's lips match the vocals. When it
  would show twice in a row, other allowed footage takes the segment in
  between, so the cut shows.
- A synced video whose own moment would open or close the segment on a
  sliver of another camera (a camera cut within `SLIVER` of either end) does
  not play it: that reads as a zoom in and straight back out.
- While someone sings, the artist is never shown out of sync: only photos,
  videos of someone else, or synced videos at their own moment.
- Otherwise each segment takes the upload used least so far across the whole
  job (ties at random, seeded with the clip name so a re-render is the same),
  and every clip opens on different footage while there is enough of it.
- photo_dump shows the photos and screenshots of the song's key moments
  (`key_shots`: the hook, choruses and drops of the videos, on the artist or
  the whole frame); the other templates show videos and end on one
  photo, so photos never interrupt footage. A clip that ends on the poster
  (`ClipRequest.poster`) is picked without its poster segment and has no
  closing photo: the poster replaces it. photo_dump never shows moving
  video: a segment that would show a video shows a still of that shot instead
  (`stills`), the frame at the view and offset it would have played.
- A synced video that does not play its own moment only lends its chorus,
  drop and hook parts, so a calm verse never shows over a drop. Long takes
  lend footage scene by scene, the scene used least first, never the scene the
  last segment showed.
- A close-up is never followed by the same member, not zoomed, in the same
  scene: that reads as a zoom in and straight back out. The whole frame
  follows instead.
- In a take with member views, moments when no member is seen (the
  audience, an empty stage; see `Take.band`) go last: footage off its own
  moment comes from moments with the band in the picture when one fits, a
  synced moment that shows mostly the audience gives way to other footage
  when there is some, and photo_dump's screenshots come only from the band
  when the video has such moments.
- Still cards (a YouTube end screen, a title card; see footage.py) are never
  shown, not even at a synced video's own moment.

**Which view.** A take with member views (from the API, see footage.py) is
cut like a multi-camera edit, mostly on the members: the lead while someone
sings, otherwise another member than the last shot showed. After `PERSON_RUN`
member shots in a row comes one shot of the whole band, so the edit breathes:
between vocals the template's `GROUP` layouts in turn (the whole frame over a
blurred copy, or a split of the members), while someone sings the whole frame,
which shows the singer at the same moment. A
take without views is shown whole: the middle crop, or the full frame when it
is wide.

Every cut shows a new picture: when a segment continues the same scene of the
same take with the same framing, it is reframed, staying close when it was
close (another member, else a close-up) and wide when it was wide.
"""

from __future__ import annotations

import itertools
import random
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from offbeat_render.ffmpeg import FILL, FIT, SPLIT, Shot
from offbeat_render.footage import LONG_TAKE, Take, View
from offbeat_render.timeline import FPS, is_image

PHOTOS_FIRST = {"photo_dump"}
STILLS = {"photo_dump"}  # never moving video: a video shot becomes a still (see `stills`)
SLIVER = 1.0  # seconds of another camera at a segment's edge that read as a glitch
FIT_SLACK = 0.05  # seconds a synced video may fall short at the end of a segment
PERSON = "person"  # a member other than the last shot showed
PERSON_RUN = 2  # member shots in a row before one of the whole band
GROUP = {  # how the whole band is shown, in turn
    "drop_transition": [SPLIT, FIT],
    "behind_the_scenes": [FIT, SPLIT],
    "base": [SPLIT, FIT],
}
DEFAULT_GROUP = [FIT]
CLOSE_UP = 1.4
DROP_SPAN = 4.0  # seconds after a drop that count as one of the song's key moments
KEY_STILLS = 8  # screenshots of key moments per job, added to photo_dump's photos
KEY_MIN = 1.0  # seconds: a key moment's piece of one scene must last this long


@dataclass
class Song:
    """What shot picking needs from the analysis."""

    vocals: list[tuple[float, float]] = field(default_factory=list)  # someone sings
    hot: list[tuple[float, float]] = field(default_factory=list)  # chorus, drop, hook

    @classmethod
    def from_analysis(cls, analysis: dict) -> Song:
        vocals = [(float(ly["start"]), float(ly["end"])) for ly in analysis.get("lyrics") or []]
        hot = [
            (float(s["start"]), float(s["end"]))
            for s in analysis.get("sections") or []
            if s.get("label") in ("chorus", "drop")
        ]
        hook = analysis.get("hook") or None
        if hook:
            hot.append((float(hook["start"]), float(hook["end"])))
        hot += [(float(d), float(d) + DROP_SPAN) for d in analysis.get("drops") or []]
        return cls(vocals=vocals, hot=sorted(hot))

    def sung(self, a: float, b: float) -> bool:
        return any(v0 < b and v1 > a for v0, v1 in self.vocals)


@dataclass(frozen=True)
class ClipRequest:
    """One clip to pick for: its name, template, segment lengths (frames) and song start."""

    name: str
    template: str
    segment_frames: list[int]
    start: float | None = None
    poster: bool = False  # the clip ends on the poster after these segments


def fits(take: Take, a: float, b: float) -> bool:
    """`take` holds the song from `a` to `b` at its own moment."""
    if take.sync is None or take.length is None:
        return False
    t0, t1 = a - take.sync, b - take.sync
    inside = t0 >= 0 and t1 <= take.length + FIT_SLACK
    return inside and not take.shows_still(t0, t1) and not sliver(take, t0, t1)


def sliver(take: Take, t0: float, t1: float) -> bool:
    """A camera cut of the take lands within `SLIVER` seconds of either end of `t0`..`t1`.

    The segment would open or close on a moment of another camera, which looks
    like a glitch: a zoom in and straight back out. A cut in the middle is the
    video's own edit and stays.
    """
    edge = min(SLIVER, (t1 - t0) / 2)
    return any(t0 + 1e-3 < c < t0 + edge or t1 - edge < c < t1 - 1e-3 for c in take.cuts)


def hot_parts(take: Take, song: Song) -> list[tuple[float, float]] | None:
    """Take-time ranges of a synced take that hold a chorus, drop or the hook."""
    if take.sync is None or not song.hot or not take.length:
        return None
    parts = [(max(0.0, h0 - take.sync), min(take.length, h1 - take.sync)) for h0, h1 in song.hot]
    return sorted((a, b) for a, b in parts if b > a)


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


def live_offset(take: Take, seconds: float, rng: random.Random) -> float:
    """A random start of `seconds` of the take, outside the still cards if it fits.

    Falls back to the longest stretch without a still card, then the whole take.
    """
    room = (take.length or 0.0) - seconds
    if not take.stills:
        return round(rng.uniform(0.0, room), 3) if room > 0 else 0.0
    live = take.live([(0.0, take.length or 0.0)])
    fit = [(a, b) for a, b in live if b - a >= seconds]
    if fit:
        a, b = rng.choice(fit)
        return round(rng.uniform(a, b - seconds), 3)
    if live:
        a, b = max(live, key=lambda r: r[1] - r[0])
        return round(min(a, max(room, 0.0)), 3)
    return round(rng.uniform(0.0, room), 3) if room > 0 else 0.0


def scene_offset(
    take: Take,
    ranges: list[tuple[float, float]],
    seconds: float,
    avoid: tuple[float, float] | None,
    used: dict[tuple, int],
    rng: random.Random,
) -> float | None:
    """Start of `seconds` of footage inside one of `ranges`, least used first.

    A range inside `avoid` (the scene the last segment showed) is not taken.
    """
    fit = [
        s
        for s in ranges
        if s[1] - s[0] >= seconds and not (avoid and avoid[0] <= s[0] and s[1] <= avoid[1])
    ]
    if not fit:
        return None
    least = min(used.get((take.path, s), 0) for s in fit)
    s0, s1 = rng.choice([s for s in fit if used.get((take.path, s), 0) == least])
    used[(take.path, (s0, s1))] = least + 1
    return round(rng.uniform(s0, s1 - seconds), 3)


def _view_shot(take: Take, view: View, offset: float, zoom: float = 1.0) -> Shot:
    return Shot(view.path, offset, FILL, zoom=zoom, source=take.path)


def frame_shot(
    take: Take,
    offset: float,
    seconds: float,
    want: str,
    sung: bool,
    last: Shot | None,
    rng: random.Random,
) -> Shot:
    """How a segment of `take` fills the picture, from who is in frame at that moment."""
    whole = Shot(take.path, offset, FIT if take.wide else FILL)
    views = take.visible(offset, offset + seconds)
    if not views:
        return whole  # nobody framed: the whole picture, never a crop through people
    if sung:
        if want == FIT:
            return whole
        return _view_shot(take, views[0], offset)
    if want == SPLIT and len(views) >= 2:
        paths = tuple(v.path for v in views[:3])
        return Shot(paths[0], offset, SPLIT, split=paths, source=take.path)
    if want in (FIT, SPLIT) and take.wide:
        return Shot(take.path, offset, FIT)
    # someone else than the last shot showed, the band before the lead
    shown = set(last.files) if last is not None and last.take == take.path else set()
    others = [v for v in views if v.path not in shown]
    pick = rng.choice(others[1:] or others or views)
    return _view_shot(take, pick, offset)


def same_picture(a: Shot, b: Shot) -> bool:
    """Two shots that would look alike back to back."""
    return (a.layout, a.files, a.zoom) == (b.layout, b.files, b.zoom)


def reframe(shot: Shot, take: Take, seconds: float, sung: bool = False) -> Shot:
    """A different framing of `shot`, so a cut inside one continuous scene still shows.

    While someone sings, a close shot stays on the same member (a close-up)."""
    views = take.visible(shot.offset, shot.offset + seconds)
    if shot.layout in (SPLIT, FIT):
        if shot.layout == SPLIT and take.wide:
            return Shot(take.path, shot.offset, FIT)
        if shot.layout == FIT and len(views) >= 2:
            paths = tuple(v.path for v in views[:3])
            return Shot(paths[0], shot.offset, SPLIT, split=paths, source=take.path)
        if views:
            return _view_shot(take, views[0], shot.offset)
        return Shot(take.path, shot.offset, FILL)
    if not shot.face:
        return Shot(take.path, shot.offset, FIT)
    others = [] if sung else [v for v in views if v.path != shot.path]
    if others:
        return _view_shot(take, others[0], shot.offset)
    if shot.zoom <= 1.0:
        return replace(shot, zoom=CLOSE_UP)
    return Shot(take.path, shot.offset, FIT) if take.wide else replace(shot, zoom=1.0)


def backs_out(prior: Shot, shot: Shot, take: Take) -> bool:
    """`shot` shows the member of the close-up `prior` again, not zoomed, in one scene."""
    if not (prior.zoom > 1.0 and prior.face and shot.face and shot.zoom <= 1.0):
        return False
    if shot.layout != FILL or shot.path != prior.path:
        return False
    lo, hi = sorted((prior.offset, shot.offset))
    return take.steady(lo, hi)


def on_member(shot: Shot) -> bool:
    """A shot close on one band member."""
    return shot.face and shot.layout == FILL


def _pool(
    template: str,
    k: int,
    segments: int,
    photos: list[Path],
    videos: list[Path],
    poster: bool,
    dump: list[Path] | None = None,
):
    """Files segment `k` of `segments` may show (see the module docstring)."""
    if template in PHOTOS_FIRST:
        return dump or photos or videos
    if photos and not poster and segments > 1 and k == segments - 1:
        return photos
    return videos or photos


def pick_shots(
    clips: Sequence[ClipRequest],
    photos: Sequence[Path],
    takes: Sequence[Take],
    song: Song | None = None,
    fps: int = FPS,
    key_stills: Sequence[Path] = (),
) -> dict[str, list[Shot]]:
    """One shot per segment for each clip, by clip name. Clips pick in the order given.

    photo_dump draws from the photos and the `key_stills` (see `key_moments`) together.
    """
    photos = [Path(p) for p in photos]
    dump = photos + [Path(p) for p in key_stills]
    by_path = {t.path: t for t in takes}
    videos = list(by_path)
    media = dump + videos
    if not media:
        return {}
    song = song or Song()
    used = dict.fromkeys(media, 0)
    scenes_used: dict[tuple, int] = {}
    openers: set[Path] = set()
    picked: dict[str, list[Shot]] = {}

    def may_show_while_sung(m: Path) -> bool:
        return is_image(m) or by_path[m].other

    for clip in clips:
        rng = random.Random(clip.name)
        group = GROUP.get(clip.template, DEFAULT_GROUP)
        shots: list[Shot] = []
        frame = 0
        wide_k = 0  # whole-band shots so far
        n = len(clip.segment_frames)
        for k, frames in enumerate(clip.segment_frames):
            seconds = frames / fps
            pool = _pool(clip.template, k, n, photos, videos, clip.poster, dump)
            prev = shots[-1].take if shots else None
            in_time: list[Path] = []
            sung = False
            a = None
            if clip.start is not None:
                a = clip.start + frame / fps
                b = a + seconds
                in_time = [m for m in pool if m in by_path and fits(by_path[m], a, b)]
                free = pool
                sung = song.sung(a, b)
                if sung:
                    free = [m for m in pool if may_show_while_sung(m)]
                # a synced moment that shows the audience, not the band, goes last
                on_band = [
                    m
                    for m in in_time
                    if not by_path[m].crowd(a - by_path[m].sync, b - by_path[m].sync)
                ]
                if in_time and not on_band and [m for m in free if m not in in_time]:
                    in_time = []
                else:
                    in_time = on_band or in_time
                if in_time and all(m == prev for m in in_time):
                    other = [m for m in free if m != prev and m not in in_time]
                    in_time = [] if other else in_time
                    free = other or free
                pool = in_time or free or pool
            frame += frames
            in_clip = {s.take for s in shots}
            fresh = [m for m in pool if m not in in_clip] or [m for m in pool if m != prev] or pool
            if k == 0:
                fresh = [m for m in fresh if m not in openers] or fresh
            least = min(used[m] for m in fresh)
            path = rng.choice([m for m in fresh if used[m] == least])
            used[path] += 1
            if k == 0:
                openers.add(path)
            if is_image(path):
                shots.append(Shot(path))
                continue

            take = by_path[path]
            prior = shots[-1] if shots and shots[-1].take == path else None
            offset = 0.0
            if path in in_time:
                offset = round(a - take.sync, 3)
            elif take.length:
                ranges = [(0.0, take.length)]
                long = take.length > LONG_TAKE and bool(take.cuts)
                if long:
                    ranges = take.scenes()
                ranges = take.live(ranges)
                hot = hot_parts(take, song)
                if hot is not None:
                    ranges = overlap(ranges, hot)
                avoid = take.scene(prior.offset) if prior else None
                band = take.band()
                found = None
                if band is not None:  # moments with the band in the picture first
                    found = scene_offset(
                        take, overlap(ranges, band), seconds, avoid, scenes_used, rng
                    )
                if found is None and (long or hot is not None or take.stills):
                    found = scene_offset(take, ranges, seconds, avoid, scenes_used, rng)
                now = a - take.sync if a is not None and take.sync is not None else None
                room = take.length - seconds
                if found is not None:
                    offset = found
                elif (
                    hot is not None
                    and now is not None
                    and 0.0 <= now <= room
                    and not take.shows_still(now, now + seconds)
                ):
                    offset = round(now, 3)  # no chorus or drop fits: the song's own moment
                else:
                    offset = live_offset(take, seconds, rng)

            run = 0  # member shots right before this one
            while run < len(shots) and on_member(shots[-1 - run]):
                run += 1
            want = PERSON
            if run >= PERSON_RUN:
                # while someone sings, the whole frame: the singer is in it, in sync
                want = FIT if sung else group[wide_k % len(group)]
                wide_k += 0 if sung else 1
            shot = frame_shot(take, offset, seconds, want, sung, shots[-1] if shots else None, rng)
            if shot.layout == FIT and shots and shots[-1].layout == FIT:
                # the full frame twice in a row: a crop in between
                shot = reframe(shot, take, seconds, sung)
            if prior is not None and same_picture(shot, prior):
                lo, hi = sorted((prior.offset, offset + seconds))
                if take.steady(lo, hi):
                    shot = reframe(shot, take, seconds, sung)
            if prior is not None and backs_out(prior, shot, take):
                # a close-up then the same member wide reads as a zoom in and back
                # out: the whole frame instead, at the same moment
                shot = Shot(take.path, shot.offset, FIT if take.wide else FILL)
            shots.append(shot)
        picked[clip.name] = shots
    return picked


def key_moments(take: Take, song: Song, n: int) -> list[Shot]:
    """Up to `n` frames of `take` at the song's key moments, for screenshots.

    A synced take gives its own moment of the hook, choruses and drops; any other
    take its scenes. Each frame is the middle of a piece of one scene at least
    `KEY_MIN` long, so never at a camera cut, and never on a still card; the
    pieces are spread over the take. A take with member views gives only
    moments when a member is seen, while it has any. They alternate between the artist (the
    lead's view, when the lead is in frame) and the whole frame.
    """
    length = take.length or 0.0
    if n <= 0 or length <= 0:
        return []
    scenes = take.scenes() or [(0.0, length)]
    band = take.band()
    hot = hot_parts(take, song)
    whole = [(0.0, length)]
    choices = [hot or whole]
    if band is not None:  # the band in the picture: at the key moments, else anywhere
        choices = [overlap(hot or whole, band), overlap(whole, band), hot or whole]
    pieces: list[tuple[float, float]] = []
    for ranges in choices:
        pieces = [(a, b) for a, b in take.live(overlap(ranges, scenes)) if b - a >= KEY_MIN]
        if pieces:
            break
    if not pieces:
        return []
    if len(pieces) > n:  # spread over the take
        pieces = [pieces[round(i * (len(pieces) - 1) / max(1, n - 1))] for i in range(n)]
    shots = []
    for k, (a, b) in enumerate(pieces):
        t = round((a + b) / 2, 3)
        lead = take.visible(t, t + 0.2)[:1]
        if k % 2 == 0 and lead and lead[0] == take.views[0]:
            shots.append(_view_shot(take, lead[0], t))
        else:
            shots.append(Shot(take.path, t, FIT if take.wide else FILL))
    return shots


def key_shots(takes: Sequence[Take], song: Song, count: int = KEY_STILLS) -> list[Shot]:
    """`count` key-moment frames over all `takes`, shared out in turn, for screenshots."""
    per = [key_moments(t, song, count) for t in takes]
    out: list[Shot] = []
    for row in itertools.zip_longest(*per):
        out += [s for s in row if s is not None]
    return list(dict.fromkeys(out))[:count]


def stills(
    picked: dict[str, list[Shot]],
    templates: dict[str, str],
    grab: Callable[[Shot], Path],
    map_: Callable[[Callable, Iterable], Iterator] = map,
) -> dict[str, list[Shot]]:
    """`picked` with every video shot of a `STILLS` template (by clip name) made a still.

    `grab(shot)` writes the shot's frame as a 1080x1920 picture. Each distinct
    shot is grabbed once for the whole job; `map_` may run the grabs in parallel.
    """
    wanted = list(
        dict.fromkeys(
            s
            for name, shots in picked.items()
            if templates.get(name) in STILLS
            for s in shots
            if not is_image(s.path)
        )
    )
    files = dict(zip(wanted, map_(grab, wanted), strict=True))
    return {
        name: [Shot(files[s]) if s in files and templates.get(name) in STILLS else s for s in shots]
        for name, shots in picked.items()
    }
