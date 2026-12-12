"""A 9:16 crop of each band member of a video, for render to cut between.

Render gets every video whole, plus one view per member: the same video from its
first to its last second, cropped around that person. So one offset shows the same
moment in all of them, and render can cut between the singer, the others and the
full frame like a multi-camera edit (contracts/media_tags.schema.json).

1. Faces are followed from frame to frame, separately in each scene: after a camera
   cut the same place in the picture is someone else.
2. Those tracks are grouped into people by their faces (SFace). Two faces in the
   picture at the same time are never the same person.
3. The artist leads, or whoever is in the picture most. Others need to be seen long
   enough to be worth a cut.
4. In each scene the crop stays still if one position keeps the face in the picture,
   and follows it smoothly if not. It jumps exactly on the camera cuts.

Render also cuts closer, by zooming CLOSE_UP times into the middle of a view. So the
face is kept in the middle, and where the video itself is so close that the zoom would
cut the face, the view shows more of the sides, over a blurred copy.

`seen` lists when the member is in their view; the crop means nothing elsewhere. The
lead's view also covers the scenes that no member's view does: it follows the largest
face in front, or shows the middle. Without it, a segment that touches such a scene
falls back to the middle of the whole video, with the singer cut off at the side.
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
    crop_size,
    ffmpeg_bin,
    offsets,
    unit,
)

WIDE = 1.2  # width / height from which a video can hold several 9:16 pictures
CLOSE_UP = 1.4  # render's own zoom
TIGHT = 0.55  # faces wider than this share of the view do not survive it
MIN_MARGIN = 0.06  # beside the face, also while the camera moves fast
MAX_VIEWS = 3  # as many as render shows at once; each one takes time to write
MIN_MEMBER_SEC = 3.0  # members seen for less are not worth a view
MIN_MEMBER_SHARE = 0.03  # the same, as a share of the video
GAP_SEC = 1.0  # a face missed for this long (a turned head) is still there
MIN_RANGE_SEC = 0.5
AWAY_SEC = 2.0  # the lead view goes back to the middle when nobody is seen for this long
RETURN_SEC = 0.7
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


def in_front(upload: Upload) -> list[Track]:
    """Tracks of the faces worth following, the longest first: no crowd, nobody behind."""
    found = sorted(tracks(upload), key=lambda t: -len(t.points))
    largest: dict[int, float] = {}
    for t in found:
        if len(t.points) * SAMPLE_SEC >= MIN_RANGE_SEC:
            largest[t.scene] = max(largest.get(t.scene, 0.0), t.size)
    least = MIN_FRAME * crop_size(upload.width, upload.height)[0] / upload.width
    found = [t for t in found if t.size >= max(least, BACKGROUND * largest.get(t.scene, 0.0))]
    return found


def largest_by_scene(found: list[Track]) -> dict[int, Track]:
    best: dict[int, Track] = {}
    for t in found:
        if t.scene not in best or t.weight > best[t.scene].weight:
            best[t.scene] = t
    return best


def members(upload: Upload) -> list[Member]:
    """The people in a video. Faces that cannot be told apart give one member at most:
    whoever is largest in each scene."""
    found = in_front(upload)
    if all(t.print is None for t in found):
        best = largest_by_scene(found)
        return [Member(list(best.values()))] if best else []
    people: list[Member] = []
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


def cast(upload: Upload, artist: np.ndarray | None) -> list[tuple[str, Member]]:
    """(name, member) of everyone worth a view, the lead first."""
    length = len(upload.shots) * SAMPLE_SEC
    least = max(MIN_MEMBER_SEC, MIN_MEMBER_SHARE * length)
    least = min(least, max(SAMPLE_SEC, MIN_SEEN * length))  # short clips
    people = [m for m in members(upload) if len(m.times) * SAMPLE_SEC >= least]
    people.sort(key=lambda m: -m.weight)
    if not people:
        return []
    lead = 0
    if artist is not None:
        close = [-1.0 if m.print is None else float(m.print @ artist) for m in people]
        if max(close) >= SAME_PERSON:
            lead = int(np.argmax(close))
    people.insert(0, people.pop(lead))
    if upload.width / upload.height < WIDE:
        people = people[:1]  # the others are in the same picture
    names = ["singer", *(f"member_{i}" for i in range(2, MAX_VIEWS + 1))]
    return list(zip(names, people[:MAX_VIEWS], strict=False))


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


def without(
    ranges: list[tuple[float, float]], others: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    """The parts of `ranges` outside `others`."""
    for a, b in others:
        ranges = [
            part
            for x, y in ranges
            for part in ((x, min(y, a)), (max(x, b), y))
            if part[1] - part[0] > 1e-6
        ]
    return ranges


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


def runs(points: list[tuple[float, Face]]) -> list[list[tuple[float, Face]]]:
    """`points` split where the face is away for long."""
    out: list[list[tuple[float, Face]]] = []
    for p in points:
        if not out or p[0] - out[-1][-1][0] > AWAY_SEC:
            out.append([])
        out[-1].append(p)
    return out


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


def plan_view(
    name: str, member: Member, upload: Upload, fill: dict[int, Track] | None = None
) -> tuple[View, bool] | None:
    """The view of `member`, and whether it differs from the plain middle crop.

    `fill`: whom to follow in the scenes without them; the middle where nobody is.
    """
    width, height = upload.width, upload.height
    w, h = crop_size(width, height)
    scenes = member.scenes()
    seen = seen_ranges(scenes, upload.cuts, len(upload.shots) * SAMPLE_SEC)
    if not seen:
        return None
    if fill is not None:
        for scene in range(len(upload.cuts) + 1):
            scenes.setdefault(scene, fill[scene].points if scene in fill else [])
        scenes = dict(sorted(scenes.items()))
    path: list[tuple[float, float, float]] = []
    moved = False
    tight: list[tuple[float, float]] = []
    bounds = [0.0, *upload.cuts, len(upload.shots) * SAMPLE_SEC]
    centre = ((width - w) / 2, (height - h) / 2)
    for scene, points in scenes.items():
        start, end = bounds[scene], bounds[scene + 1]
        # for most of the scene: one look into the camera must not frame all of it
        near = sum(f.w * width > TIGHT * w for _, f in points) * SAMPLE_SEC
        if width / height >= WIDE and near >= max(SAMPLE_SEC, (end - start) / 3):
            tight.append((start, end))
        part: list[tuple[float, float, float]] = []
        for run in runs(points) if fill is not None else [points]:
            times, left, top = follow(run, width, height)
            # back to the middle while nobody is there to follow
            if fill is not None and times[0] - (part[-1][0] if part else start) > AWAY_SEC:
                part.append((part[-1][0] + RETURN_SEC if part else start, *centre))
                part.append((times[0] - RETURN_SEC, *centre))
            part += [(times[i], left[i], top[i]) for i in thin(times, left, top)]
        if not part:
            part = [(start, *centre)]
        elif fill is not None and end - part[-1][0] > AWAY_SEC:
            part.append((part[-1][0] + RETURN_SEC, *centre))
        moved |= any(abs(x - centre[0]) + abs(y - centre[1]) >= 2 for _, x, y in part)
        if path:
            # jump between the last old frame and the first new one
            held = path[-1][1:]
            while path and path[-1][0] >= start - 0.008:
                path.pop()
            path.append((start - 0.008, *held))
            path.append((start - 0.004, *part[0][1:]))
        path += part
    t, x, y = (np.array(v, dtype=float) for v in zip(*path, strict=True))
    return View(name, seen, t, x, y, tight), bool(moved or tight)


def plan(upload: Upload, artist: np.ndarray | None) -> list[View]:
    """The views of a video, the lead first; none if the middle crop is fine."""
    people = cast(upload, artist)
    if not people:
        return []
    fill = largest_by_scene(in_front(upload)) if upload.width / upload.height >= WIDE else None
    planned = [
        plan_view(name, m, upload, fill if i == 0 else None) for i, (name, m) in enumerate(people)
    ]
    if planned[0] is None or (len(people) == 1 and not planned[0][1]):
        return []
    views = [p[0] for p in planned if p is not None]
    if fill is not None:
        lead, *others = views
        for v in others:
            # more room takes long to write, so only the lead has it and shows these scenes
            v.seen, v.tight = without(v.seen, v.tight), []
        others = [v for v in others if v.seen]
        theirs = without([r for v in others for r in v.seen], lead.seen)
        theirs = [(a, b) for a, b in theirs if b - a >= GAP_SEC]
        end = len(upload.shots) * SAMPLE_SEC
        lead.seen = [(round(a, 3), round(b, 3)) for a, b in without([(0.0, end)], theirs)]
        views = [lead, *others]
    return views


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
    # rounded up, so no frame comes out before the camera cut it follows
    parts = [f"[0:v:0]fps={FPS}:start_time=0:round=up,{before}split={len(views)}{names}"]
    for i, v in enumerate(views):
        x, y = (path_expr(v.times, pixels * scale) for pixels in (v.left, v.top))
        crop = f"crop={w}:{h}:x='{x}':y='{y}':exact=1"
        end = f"setsar=1,format=yuv420p[v{i}]"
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
    """Write `<video>.<member>.mp4` for each view, all in one pass over the video."""
    out_dir.mkdir(parents=True, exist_ok=True)
    outs = [out_dir / f"{path.stem}.{v.name}.mp4" for v in views]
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
                cmd += ["-crf", "18", "-g", "60", str(out)]
            if run(cmd, errors, stop) == 0:
                return outs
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
