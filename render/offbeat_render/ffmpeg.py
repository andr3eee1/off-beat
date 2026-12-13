"""One clip as one ffmpeg run: a 1080x1920 MP4 whose every cut lands on its planned frame.

Each segment shows one `Shot`: a photo, or a video file from `offset` seconds in.
How the shot fills the 9:16 picture is its `layout`:

- fill: scaled to cover the picture and cropped in the middle. A member view
  from the API is already 9:16, so it is shown as it is. `zoom` > 1 is a
  close-up on the upper middle, where the face of a framed person sits.
- fit: the whole frame across the middle, on a blurred, darker copy of itself.
- split: the files in `split` (two or three member views, all at `offset`)
  stacked as horizontal strips, each cropped around its upper middle.

With a poster, the clip's last segment is the poster (`compose_poster`), joined
after the punches and overlay so nothing covers it.

The segments are joined, then a short zoom punch eases out of every cut into a
band member's view (never into a photo or a frame without a face, and never a
close-up on one), and the template's overlay (text, flash) is drawn on top.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from offbeat_render.timeline import HEIGHT, WIDTH, ClipPlan, is_image

FILL, FIT, SPLIT = "fill", "fit", "split"
FACE_ROW = 0.3  # a framed person's face sits this far down the picture
PUNCH = 0.08  # the picture starts this much zoomed in after a cut ...
PUNCH_FRAMES = 6  # ... and settles back over this many frames
# x264: superfast at crf 22 looks the same as veryfast at crf 20 (SSIM 0.9921 against
# 0.9922 on a 1080x1920 live video) and encodes about a third faster, for files ~16% larger
PRESET = "superfast"
CRF = 22
# subme=0 on top of superfast: ~11% faster at SSIM 0.99083 against 0.99088 (whole frame
# and member crops alike) for files ~1.5% larger, so the 18-20 s clips of #221 still
# render 10 at a time in under 60 s
X264_PARAMS = "subme=0"


@dataclass(frozen=True)
class Shot:
    """What one segment shows. `source` is the whole video a view was cut from."""

    path: Path
    offset: float = 0.0
    layout: str = FILL
    zoom: float = 1.0
    split: tuple[Path, ...] = ()
    source: Path | None = None

    @property
    def take(self) -> Path:
        """The video this shot comes from (itself unless it is a view of another)."""
        return self.source or self.path

    @property
    def face(self) -> bool:
        """Shows a band member's view (or several), so a zoom lands on a face."""
        return self.source is not None

    @property
    def files(self) -> tuple[Path, ...]:
        """The files the segment decodes."""
        return self.split if self.layout == SPLIT and self.split else (self.path,)


def as_shot(item: Path | str | Shot) -> Shot:
    """A plain path is a shot from the start of the file."""
    return item if isinstance(item, Shot) else Shot(Path(item))


def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise RuntimeError("ffmpeg not found on PATH")
    return exe


def _cover(w: int, h: int) -> str:
    return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"


def layout_filter(i: int, shot: Shot, inputs: list[str]) -> str:
    """Filter graph from the trimmed inputs (`inputs`, one label per file) to `[v{i}]`."""
    src = inputs[0]
    if shot.layout == FIT:
        small = _cover(WIDTH // 4, HEIGHT // 4)
        return (
            f"{src}split[b{i}][f{i}];"
            # blur a small copy: far cheaper than blurring at full size, looks the same
            f"[b{i}]{small},boxblur=10:2,eq=brightness=-0.12,scale={WIDTH}:{HEIGHT}[bg{i}];"
            f"[f{i}]scale={WIDTH}:-2[fg{i}];"
            f"[bg{i}][fg{i}]overlay=0:(H-h)/2,setsar=1[v{i}]"
        )
    if shot.layout == SPLIT and len(inputs) > 1:
        strip = HEIGHT // len(inputs)
        last = HEIGHT - strip * (len(inputs) - 1)
        parts = []
        for k, label in enumerate(inputs):
            h = last if k == len(inputs) - 1 else strip
            parts.append(
                f"{label}scale={WIDTH}:{h}:force_original_aspect_ratio=increase,"
                f"crop={WIDTH}:{h}:(iw-ow)/2:'clip(ih*{FACE_ROW}-oh/2,0,ih-oh)'[q{i}_{k}]"
            )
        stack = "".join(f"[q{i}_{k}]" for k in range(len(inputs)))
        parts.append(f"{stack}vstack=inputs={len(inputs)},setsar=1[v{i}]")
        return ";".join(parts)
    chain = _cover(WIDTH, HEIGHT)
    if shot.zoom > 1.0 and shot.face:
        z = f"{shot.zoom:.3f}"
        chain += f",crop=iw/{z}:ih/{z}:(iw-ow)/2:'(ih-oh)*{FACE_ROW}',scale={WIDTH}:{HEIGHT}"
    return f"{src}{chain},setsar=1[v{i}]"


def punch_filter(punches: dict[int, float], fps: int) -> str | None:
    """zoompan that starts zoomed in by `punches[frame]` at each frame and eases back.

    The zoom only changes the picture, never the timing: one frame in, one frame out.
    """
    terms = [
        f"{p}*between(in,{f},{f + PUNCH_FRAMES - 1})*pow(1-(in-{f})/{PUNCH_FRAMES},2)"
        for f, p in sorted(punches.items())
        if p > 0
    ]
    if not terms:
        return None
    z = "1+" + "+".join(terms)
    return f"zoompan=z='{z}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={WIDTH}x{HEIGHT}:fps={fps}"


def still_command(shot: Shot, out: Path) -> list[str]:
    """ffmpeg command writing the first frame of `shot`, laid out at 1080x1920, to `out`.

    The frame is framed exactly as the segment would show it (view, close-up,
    fit or split), so holding it looks like a photo of that shot.
    """
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y"]
    filters, labels = [], []
    for k, path in enumerate(shot.files):
        if shot.offset > 0:
            cmd += ["-ss", f"{shot.offset:.3f}"]
        cmd += ["-stream_loop", "-1", "-i", str(path)]
        filters.append(f"[{k}:v]trim=end_frame=1,setpts=PTS-STARTPTS[s0_{k}]")
        labels.append(f"[s0_{k}]")
    filters.append(layout_filter(0, shot, labels))
    cmd += ["-filter_complex", ";".join(filters), "-map", "[v0]"]
    return [*cmd, "-frames:v", "1", "-q:v", "2", str(out)]


def grab_still(shot: Shot, out: Path) -> Path:
    """Write the still of `shot` (see `still_command`) and return its path."""
    proc = subprocess.run(still_command(shot, Path(out)), capture_output=True, text=True)
    if proc.returncode != 0 or not Path(out).is_file():
        raise RuntimeError(f"ffmpeg failed grabbing a still of {shot.path}: {proc.stderr.strip()}")
    return Path(out)


def compose_poster(src: Path, out: Path) -> Path:
    """The poster as a 1080x1920 picture: shown whole (no text cropped), centred on a
    blurred, darker copy of itself when it is not 9:16."""
    small = _cover(WIDTH // 4, HEIGHT // 4)
    graph = (
        f"[0:v]split[b][f];[b]{small},boxblur=10:2,eq=brightness=-0.12,scale={WIDTH}:{HEIGHT}[bg];"
        f"[f]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
    )
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src)]
    cmd += ["-filter_complex", graph, "-map", "[v]", "-frames:v", "1", "-q:v", "2", str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed on the poster {src}: {proc.stderr.strip()}")
    return Path(out)


def default_punches(plan: ClipPlan) -> dict[int, float]:
    """A small punch on every cut inside the clip (not on its first frame)."""
    return dict.fromkeys(plan.frames[1:-1], PUNCH)


def build_command(
    plan: ClipPlan,
    audio: Path,
    media: list[Path | Shot],
    out: Path,
    overlay: str | None = None,
    threads: int | None = None,
    punches: dict[int, float] | None = None,
    preset: str = PRESET,
    poster: bool = False,
) -> list[str]:
    """ffmpeg command for `plan`, segment k showing `media[k % len(media)]`.

    `overlay` is a filter chain drawn on the joined video; its frame counter `n`
    starts at the clip start. `punches` (frame -> zoom) default to
    `default_punches`; {} means none. `threads` caps filter and encoder threads,
    so clips rendering at once share the CPU. `poster`: the last segment is the
    poster, joined after the punches and overlay so no text or zoom covers it.
    """
    if not media:
        raise ValueError("need at least one photo or video")
    shots = [as_shot(m) for m in media]
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y"]
    if threads:
        cmd += ["-filter_complex_threads", str(threads)]
    filters: list[str] = []
    n_in = 0
    seg_frames = plan.segment_frames
    for i, n in enumerate(seg_frames):
        shot = shots[i % len(shots)]
        if is_image(shot.path):
            # decode and scale the photo once, then repeat that frame: looping the
            # input instead re-decodes a full-size photo every frame
            cmd += ["-framerate", str(plan.fps), "-i", str(shot.path)]
            filters.append(
                f"[{n_in}:v]{_cover(WIDTH, HEIGHT)},setsar=1,loop=loop={n - 1}:size=1:start=0,"
                f"setpts=N/({plan.fps}*TB),trim=end_frame={n}[v{i}]"
            )
            n_in += 1
            continue
        labels = []
        for k, path in enumerate(shot.files):
            if shot.offset > 0:
                cmd += ["-ss", f"{shot.offset:.3f}"]
            # looping only matters when a file is shorter than its segment
            cmd += ["-stream_loop", "-1", "-i", str(path)]
            filters.append(
                f"[{n_in}:v]fps={plan.fps},trim=end_frame={n},setpts=PTS-STARTPTS[s{i}_{k}]"
            )
            labels.append(f"[s{i}_{k}]")
            n_in += 1
        filters.append(layout_filter(i, shot, labels))

    cmd += ["-ss", f"{plan.start:.3f}", "-t", f"{plan.duration:.3f}", "-i", str(audio)]
    # with a poster, its segment joins after the punches and overlay, so nothing covers it
    body = len(seg_frames) - 1 if poster and len(seg_frames) > 1 else len(seg_frames)
    joined = "".join(f"[v{i}]" for i in range(body))
    punches = default_punches(plan) if punches is None else punches
    # zoom only into a segment that shows a face
    faces = {f for k, f in enumerate(plan.frames[:body]) if shots[k % len(shots)].face}
    punch = punch_filter({f: p for f, p in punches.items() if f in faces}, plan.fps)
    post = "".join(f"{f}," for f in (punch, overlay) if f)
    if body == len(seg_frames):
        filters.append(f"{joined}concat=n={body}:v=1:a=0,{post}format=yuv420p[v]")
    else:
        filters.append(f"{joined}concat=n={body}:v=1:a=0,{post}format=yuv420p[body]")
        filters.append(f"[body][v{body}]concat=n=2:v=1:a=0,format=yuv420p[v]")
    cmd += ["-filter_complex", ";".join(filters), "-map", "[v]", "-map", f"{n_in}:a"]
    cmd += ["-frames:v", str(plan.total_frames), "-t", f"{plan.duration:.3f}"]
    cmd += ["-r", str(plan.fps), "-c:v", "libx264", "-preset", preset, "-crf", str(CRF)]
    cmd += ["-x264-params", X264_PARAMS]
    cmd += ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    if threads:
        cmd += ["-threads", str(threads)]
    return [*cmd, str(out)]


# Windows allows 32,767 characters on one command line; a karaoke clip's filter graph
# (one drawtext per word) can be longer on its own.
WINDOWS_LIMIT = 30000


def fit_command_line(cmd: list[str], out: Path) -> tuple[list[str], Path | None]:
    """On Windows, move a too-long filter graph into a file ffmpeg reads (-/filter_complex).
    Elsewhere, or when the command fits, it stays exactly as it is."""
    if os.name != "nt" or "-filter_complex" not in cmd:
        return cmd, None
    if len(subprocess.list2cmdline(cmd)) < WINDOWS_LIMIT:
        return cmd, None
    i = cmd.index("-filter_complex")
    script = out.with_name(out.stem + ".filter.txt")
    script.write_text(cmd[i + 1], encoding="utf-8")
    return [*cmd[:i], "-/filter_complex", str(script), *cmd[i + 2 :]], script


def render_clip(
    plan: ClipPlan,
    audio: Path,
    media: list[Path | Shot],
    out: Path,
    overlay: str | None = None,
    threads: int | None = None,
    punches: dict[int, float] | None = None,
    poster: bool = False,
) -> dict:
    """Render one clip and return a summary of what was written."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_command(plan, Path(audio), media, out, overlay, threads, punches, poster=poster)
    cmd, script = fit_command_line(cmd, out)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True)
    finally:
        if script:
            script.unlink(missing_ok=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip()[-2000:]}")
    return {
        "path": str(out),
        "start": plan.start,
        "end": plan.end,
        "duration_sec": round(plan.duration, 3),
        "cuts": plan.cuts,
    }
