"""A 9:16 crop of each band member of a video, for render to cut between.

Render gets every video whole, plus one view per member: the same video from its
first to its last second, cropped around that person. So one offset shows the same
moment in all of them, and render can cut between the singer, the others and the
full frame like a multi-camera edit (contracts/media_tags.schema.json).

1. Faces are followed from frame to frame, separately in each scene: after a camera
   cut the same place in the picture is someone else.
2. Those tracks are grouped into people by their faces (SFace). Two faces in the
   picture at the same time are never the same person.
3. The artist leads, or whoever is in the picture most. The others must come back:
   the band is in scene after scene, a fan in one or two. A smaller face behind the
   others counts when it is in the picture together with the lead. Who is never there
   with the lead must be filmed alone: people together without the lead are the audience.
4. In each scene the crop stays still if one position keeps the face in the picture,
   and follows it smoothly if not. It jumps exactly on the camera cuts.

Render also cuts closer, by zooming CLOSE_UP times into the middle of a view. So the
face is kept in the middle, and where the video itself is so close that the zoom would
cut the face, the view shows more of the sides, over a blurred copy.

`seen` lists when the member is in their view; the crop means nothing elsewhere.
A video the middle crop already suits gets no views.
"""

from __future__ import annotations

import subprocess
import tempfile
import threading
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .faces import (
    BACKGROUND,
    HEIGHT,
    MARGIN_BOTTOM,
    MARGIN_TOP,
    MARGIN_X,
    MIN_FRAME,
    MIN_SEEN,
    SAME_PERSON,
    SAMPLE_SEC,
    Face,
    Stopped,
    Upload,
    allowed,
    audience,
    crop_size,
    ffmpeg_bin,
    offsets,
    unit,
)

WIDE = 1.2  # width / height from which a video can hold several 9:16 pictures
CLOSE_UP = 1.4  # render's own zoom
TIGHT = 0.55  # faces wider than this share of the view do not survive it
MIN_MARGIN = 0.06  # beside the face, also while the camera moves fast
MAX_VIEWS = 5  # each one takes time to write
MIN_MEMBER_SEC = 3.0  # members seen for less are not worth a view
MIN_MEMBER_SHARE = 0.03  # the same, as a share of the video; not for who comes back
MIN_BEHIND = 0.06  # of the crop's width; smaller faces behind the lead all look alike
COMES_BACK = 3  # scenes; whoever is in this many belongs to the band
STAYS = 0.2  # or this share of the video, when it has few camera cuts
GAP_SEC = 1.0  # a face missed for this long (a turned head) is still there
MIN_RANGE_SEC = 0.5
MAX_STEP = 1.5  # how far a face moves between two looks, in face sizes
FPS = 30
MIN_SIDE = 1080  # smaller videos are enlarged before a moving crop, so it does not jump


@dataclass
class Track:
    """One face followed through one scene."""

    scene: int
    points: list[tuple[float, Face]] = field(default_factory=list)

    @property
    def print(self) -> np.ndarray | None:
        prints = [f.print for _, f in self.points if f.print is not None]
        return unit(np.sum(prints, axis=0)) if prints else None

    @property
    def weight(self) -> float:
        return sum(f.area for _, f in self.points)

    @property
    def size(self) -> float:
        return float(np.median([f.w for _, f in self.points]))


@dataclass
class Member:
    tracks: list[Track]

    @property
    def print(self) -> np.ndarray | None:
        # longer tracks count more
        prints = [t.print * len(t.points) for t in self.tracks if t.print is not None]
        return unit(np.sum(prints, axis=0)) if prints else None

    @property
    def times(self) -> set[float]:
        return {sec for t in self.tracks for sec, _ in t.points}

    @property
    def weight(self) -> float:
        return sum(t.weight for t in self.tracks)

    def scenes(self) -> dict[int, list[tuple[float, Face]]]:
        found: dict[int, list[tuple[float, Face]]] = {}
        for track in self.tracks:
            found.setdefault(track.scene, []).extend(track.points)
        return {k: sorted(found[k], key=lambda p: p[0]) for k in sorted(found)}


@dataclass
class View:
    """Where the crop of one member is: corner points of its path, in source pixels."""

    name: str
    seen: list[tuple[float, float]]
    times: np.ndarray
    left: np.ndarray
    top: np.ndarray
    tight: list[tuple[float, float]] = field(default_factory=list)  # close-ups


# -- who is in the video -----------------------------------------------------------


def tracks(upload: Upload) -> list[Track]:
    done: list[Track] = []
    open_: list[Track] = []
    for shot in upload.shots:
        scene = bisect_right(upload.cuts, shot.sec)
        still = [t for t in open_ if t.scene == scene and shot.sec - t.points[-1][0] <= GAP_SEC]
        pairs = []
        for i, track in enumerate(still):
            last = track.points[-1][1]
            for j, f in enumerate(shot.faces):
                size = max(last.w, f.w), max(last.h, f.h)
                step = np.hypot((f.x - last.x) / size[0], (f.y - last.y) / size[1])
                if step <= MAX_STEP:
                    pairs.append((step, i, j))
        taken_tracks, taken_faces = set(), set()
        for _, i, j in sorted(pairs):
            if i not in taken_tracks and j not in taken_faces:
                still[i].points.append((shot.sec, shot.faces[j]))
                taken_tracks.add(i)
                taken_faces.add(j)
        new = [
            Track(scene, [(shot.sec, f)]) for j, f in enumerate(shot.faces) if j not in taken_faces
        ]
        done += new
        open_ = still + new
    return done


def in_front(upload: Upload, found: list[Track]) -> list[Track]:
    """Tracks of the faces worth following: no crowd, nobody behind."""
    largest: dict[int, float] = {}
    for t in found:
        if len(t.points) * SAMPLE_SEC >= MIN_RANGE_SEC:
            largest[t.scene] = max(largest.get(t.scene, 0.0), t.size)
    least = smallest(upload, MIN_FRAME)
    return [t for t in found if t.size >= max(least, BACKGROUND * largest.get(t.scene, 0.0))]


def smallest(upload: Upload, share: float) -> float:
    """A share of the crop's width, as a share of the picture's."""
    return share * crop_size(upload.width, upload.height)[0] / upload.width


def largest_by_scene(found: list[Track]) -> dict[int, Track]:
    best: dict[int, Track] = {}
    for t in found:
        if t.scene not in best or t.weight > best[t.scene].weight:
            best[t.scene] = t
    return best


def members(upload: Upload, found: list[Track] | None = None) -> list[Member]:
    """The people in front in a video. Faces that cannot be told apart give one member
    at most: whoever is largest in each scene."""
    found = in_front(upload, longest_first(upload)) if found is None else found
    if all(t.print is None for t in found):
        best = largest_by_scene(found)
        return [Member(list(best.values()))] if best else []
    return group(found, [])


def longest_first(upload: Upload) -> list[Track]:
    return sorted(tracks(upload), key=lambda t: -len(t.points))


def group(found: list[Track], people: list[Member]) -> list[Member]:
    """Add each track to the person it looks like, or to a new one."""
    for track in found:  # longest first: their average print is the most reliable
        if track.print is None:
            continue  # gone before anyone could tell who it was
        when = {sec for sec, _ in track.points}
        near = [
            (float(p.print @ track.print), i) for i, p in enumerate(people) if not when & p.times
        ]
        score, i = max(near, default=(-1.0, -1))
        if score >= SAME_PERSON:
            people[i].tracks.append(track)
        else:
            people.append(Member([track]))
    return people


def choose_lead(people: list[Member], artist: np.ndarray | None) -> Member:
    if artist is not None:
        known = [m for m in people if m.print is not None]
        best = max(known, key=lambda m: float(m.print @ artist), default=None)
        if best is not None and float(best.print @ artist) >= SAME_PERSON:
            return best
    return max(people, key=lambda m: m.weight)


def cast(upload: Upload, artist: np.ndarray | None) -> list[tuple[str, Member]]:
    """(name, member) of everyone worth a view, the lead first."""
    length = len(upload.shots) * SAMPLE_SEC
    short = max(SAMPLE_SEC, MIN_SEEN * length)  # enough in a short clip
    least = min(max(MIN_MEMBER_SEC, MIN_MEMBER_SHARE * length), short)
    every = longest_first(upload)
    front = in_front(upload, every)
    people = [m for m in members(upload, front) if len(m.times) * SAMPLE_SEC >= least]
    if not people:
        return []
    lead = choose_lead(people, artist)
    chosen = [lead]
    if upload.width / upload.height >= WIDE and lead.print is not None:  # else one picture
        chosen += others(upload, every, front, lead)
    names = ["singer", *(f"member_{i}" for i in range(2, MAX_VIEWS + 1))]
    return list(zip(names, chosen[:MAX_VIEWS], strict=False))


def others(upload: Upload, every: list[Track], front: list[Track], lead: Member) -> list[Member]:
    """The rest of the band, the most seen first: not the audience."""
    length = len(upload.shots) * SAMPLE_SEC
    least = min(MIN_MEMBER_SEC, max(SAMPLE_SEC, MIN_SEEN * length))
    with_lead = {t.scene for t in lead.tracks}
    in_lead = {id(t) for t in lead.tracks}
    ahead = [t for t in front if id(t) not in in_lead]
    in_ahead = {id(t) for t in front}
    size = smallest(upload, MIN_BEHIND)
    behind = [t for t in every if id(t) not in in_ahead and t.scene in with_lead and t.size >= size]
    # the lead takes part, so a face that is the lead's does not become someone new
    people = group(behind, group(ahead, [Member(list(lead.tracks))]))[1:]

    count = {shot.sec: len(shot.faces) for shot in upload.shots}

    def in_band(m: Member) -> bool:
        seconds = len(m.times) * SAMPLE_SEC
        scenes = {t.scene for t in m.tracks}
        if seconds < least or (len(scenes) < COMES_BACK and seconds < STAYS * length):
            return False
        return bool(scenes & with_lead) or np.median([count[sec] for sec in m.times]) < 2

    return sorted(filter(in_band, people), key=lambda m: -m.weight)


# -- where the crops go ------------------------------------------------------------


def seen_ranges(
    scenes: dict[int, list[tuple[float, Face]]], cuts: list[float], end: float
) -> list[tuple[float, float]]:
    """When a member is in the picture. Short misses are filled in."""
    bounds = [0.0, *cuts, end]
    ranges: list[list[float]] = []
    for scene, points in scenes.items():
        first, last = bounds[scene], max(bounds[scene], min(bounds[scene + 1], end))
        runs = [[points[0][0], points[0][0]]]
        for sec, _ in points[1:]:
            if sec - runs[-1][1] > GAP_SEC:
                runs.append([sec, sec])
            runs[-1][1] = sec
        for a, b in runs:
            # looks are SAMPLE_SEC apart: a face there on the first one was there before
            a = first if a - first <= 2 * SAMPLE_SEC else a
            b = last if last - b <= 2 * SAMPLE_SEC else b
            if ranges and a - ranges[-1][1] < 1e-6:
                ranges[-1][1] = b  # in the picture on both sides of a camera cut
            else:
                ranges.append([a, b])
    return [(round(a, 3), round(b, 3)) for a, b in ranges if b - a >= MIN_RANGE_SEC]


def thin(times: np.ndarray, left: np.ndarray, top: np.ndarray) -> list[int]:
    """Points to keep so straight lines between them stay within a pixel of the path."""
    keep = {0, len(times) - 1}
    todo = [(0, len(times) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        t = times[a : b + 1]
        off = np.zeros(len(t))
        for v in (left, top):
            off = np.maximum(off, np.abs(v[a : b + 1] - np.interp(t, t[[0, -1]], v[[a, b]])))
        if off.max() > 1.0:
            middle = a + int(off.argmax())
            keep.add(middle)
            todo += [(a, middle), (middle, b)]
    return sorted(keep)


def follow(points: list[tuple[float, Face]], width: int, height: int):
    """(times, left, top) of a crop that keeps the face near its middle."""
    w, h = crop_size(width, height)
    times = np.array([sec for sec, _ in points])
    found = [f for _, f in points]
    xs = [allowed(f.x, f.w, w, width, MARGIN_X, MARGIN_X) for f in found]
    ys = [allowed(f.y, f.h, h, height, MARGIN_TOP, MARGIN_BOTTOM) for f in found]
    hard_xs = [allowed(f.x, f.w, w, width, MIN_MARGIN, MIN_MARGIN) for f in found]
    hard_ys = [allowed(f.y, f.h, h, height, 0, 0) for f in found]
    middle = float(np.median([f.x for f in found])) * width - w / 2
    middle = min(max(middle, 0.0), float(width - w))
    left = offsets(times, xs, hard_xs, middle)
    return times, left, offsets(times, ys, hard_ys, (height - h) / 2)


def plan_view(name: str, member: Member, upload: Upload) -> tuple[View, bool] | None:
    """The view of `member`, and whether it differs from the plain middle crop."""
    width, height = upload.width, upload.height
    w, h = crop_size(width, height)
    scenes = member.scenes()
    length = len(upload.shots) * SAMPLE_SEC
    seen = seen_ranges(scenes, upload.cuts, length)
    if not seen:
        return None
    path: list[tuple[float, float, float]] = []
    moved = False
    tight: list[tuple[float, float]] = []
    bounds = [0.0, *upload.cuts, length]
    for scene, points in scenes.items():
        start, end = bounds[scene], bounds[scene + 1]
        # for most of the scene: one look into the camera must not frame all of it
        near = sum(f.w * width > TIGHT * w for _, f in points) * SAMPLE_SEC
        if width / height >= WIDE and near >= max(SAMPLE_SEC, (end - start) / 3):
            tight.append((start, end))
        times, left, top = follow(points, width, height)
        moved |= np.abs(left - (width - w) / 2).max() + np.abs(top - (height - h) / 2).max() >= 2
        if path:
            # jump between the last old frame and the first new one
            held = path[-1][1:]
            while path and path[-1][0] >= start - 0.008:
                path.pop()
            path.append((start - 0.008, *held))
            path.append((start - 0.004, left[0], top[0]))
        path += [(times[i], left[i], top[i]) for i in thin(times, left, top)]
    t, x, y = (np.array(v, dtype=float) for v in zip(*path, strict=True))
    return View(name, seen, t, x, y, tight), bool(moved or tight)


def plan(upload: Upload, artist: np.ndarray | None) -> list[View]:
    """The views of a video, the lead first; none if the middle crop is fine, or if
    there is only the audience to see: render shows a video without views whole."""
    if audience(upload, artist):
        return []
    views = [plan_view(name, m, upload) for name, m in cast(upload, artist)]
    views = [v for v in views if v is not None]
    if len(views) == 1 and not views[0][1]:
        return []
    return [view for view, _ in views]


# -- writing them ------------------------------------------------------------------


def path_expr(times: np.ndarray, pixels: np.ndarray) -> str:
    """ffmpeg expression for straight lines between the points, constant outside them.

    The lines are the leaves of a binary search on `t`: ffmpeg refuses one long sum,
    and a song-long video can have hundreds of points.
    """
    if np.ptp(pixels) < 0.01:
        return f"{pixels[0]:.2f}"

    def lines(first: int, last: int) -> str:
        if last - first == 1:
            rise = pixels[last] - pixels[first]
            if abs(rise) < 0.01:
                return f"{pixels[first]:.2f}"
            slope = rise / (times[last] - times[first])
            since = f"(clip(t,{times[0]:.4f},{times[-1]:.4f})-{times[first]:.4f})"
            return f"{pixels[first]:.2f}+({slope:.3f})*{since}"
        middle = (first + last) // 2
        return f"if(lt(t,{times[middle]:.4f}),{lines(first, middle)},{lines(middle, last)})"

    return lines(0, len(times) - 1)


def graph(views: list[View], width: int, height: int) -> str:
    """ffmpeg filter graph with one output [v0], [v1], ... per view."""
    w, h = crop_size(width, height)
    scale = max(1.0, MIN_SIDE / h)
    if not any(np.ptp(v.left) > 0 or np.ptp(v.top) > 0 for v in views):
        scale = 1.0
    full_w, full_h = (2 * round(v * scale / 2) for v in (width, height))
    # even sizes for the encoder, never larger than the picture
    w, h = (max(2, 2 * int(v * scale / 2)) for v in (w, h))
    before = f"scale={full_w}:{full_h}," if scale > 1 else ""
    after = f",scale=-2:{HEIGHT}" if h > HEIGHT else ""
    names = "".join(f"[s{i}]" for i in range(len(views)))
    parts = [f"[0:v:0]{before}split={len(views)}{names}"]
    for i, v in enumerate(views):
        x, y = (path_expr(v.times, pixels * scale) for pixels in (v.left, v.top))
        crop = f"crop={w}:{h}:x='{x}':y='{y}':exact=1"
        # crop before fps: the cuts are in the video's own times
        end = f"fps={FPS}:start_time=0,setsar=1,format=yuv420p[v{i}]"
        if not v.tight:
            parts.append(f"[s{i}]{crop}{after},{end}")
            continue
        room = min(2 * int(w * CLOSE_UP / 2), full_w)
        sides = f"crop={room}:{h}:x='clip({x}-{(room - w) // 2},0,{full_w - room})':y=0:exact=1"
        when = "+".join(f"between(t,{a - 0.004:.4f},{b - 0.004:.4f})" for a, b in v.tight)
        parts += [
            f"[s{i}]split[n{i}][r{i}]",
            f"[n{i}]{crop},split[c{i}][d{i}]",
            f"[d{i}]scale=54:96,gblur=sigma=3,scale={w}:{h}:flags=bicubic,setsar=1[b{i}]",
            f"[r{i}]{sides},scale={w}:-2,setsar=1[f{i}]",
            f"[b{i}][f{i}]overlay=0:(H-h)/2[t{i}]",
            f"[c{i}]setsar=1[e{i}]",
            f"[e{i}][t{i}]overlay=0:0:enable='{when}'{after},{end}",
        ]
    return ";\n".join(parts)


def write(
    path: Path,
    views: list[View],
    out_dir: Path,
    width: int,
    height: int,
    stop: threading.Event | None = None,
) -> list[Path]:
    """Write `<video>.<member>.mp4` for each view, all in one pass over the video.

    They get their names when all are finished: a file with a view's name always plays."""
    out_dir.mkdir(parents=True, exist_ok=True)
    outs = [out_dir / f"{path.stem}.{v.name}.mp4" for v in views]
    parts = [out.with_name(f"{out.name}.part") for out in outs]
    try:
        encode(path, views, parts, width, height, stop)
        for part, out in zip(parts, outs, strict=True):
            part.replace(out)
    finally:
        for part in parts:
            part.unlink(missing_ok=True)
    return outs


def encode(
    path: Path,
    views: list[View],
    outs: list[Path],
    width: int,
    height: int,
    stop: threading.Event | None,
) -> None:
    with tempfile.TemporaryDirectory(prefix="offbeat_views_") as tmp:
        script, errors = Path(tmp) / "graph.txt", Path(tmp) / "errors.txt"
        script.write_text(graph(views, width, height), encoding="utf-8")
        # in a file: too long for a Windows command line. The option's name depends
        # on the ffmpeg version: new ones dropped -filter_complex_script
        for option in ("-/filter_complex", "-filter_complex_script"):
            cmd = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
            cmd += ["-i", str(path), option, str(script)]
            for i, out in enumerate(outs):
                # for render to read, not to publish: speed matters more than size.
                # No sound: render takes the sync from the whole video
                cmd += ["-map", f"[v{i}]", "-an", "-c:v", "libx264", "-preset", "ultrafast"]
                cmd += ["-crf", "18", "-g", "60", "-f", "mp4", str(out)]
            if run(cmd, errors, stop) == 0:
                return
            tail = errors.read_text(encoding="utf-8", errors="replace").strip()[-300:]
            if "filter_complex" not in tail:
                break
    raise RuntimeError(f"ffmpeg failed: {tail}")


def run(cmd: list[str], errors: Path, stop: threading.Event | None) -> int:
    """Run ffmpeg, and end it as soon as `stop` is set: render needs the CPU then."""
    with open(errors, "wb") as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err)
        while True:
            try:
                return proc.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                if stop is not None and stop.is_set():
                    proc.kill()
                    proc.wait()
                    raise Stopped from None
