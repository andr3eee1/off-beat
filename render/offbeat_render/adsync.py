"""SyncScout: the music cut laid under the brand's own ad video.

1. Scene changes: ffmpeg's scene score for every frame of the ad (on a small
   copy, so a 30 s ad takes about a second). A change is a frame scoring at
   least `MIN_SCENE`. The biggest one wins; every change within `TIE` of the
   top score counts as the biggest (hard cuts often all score 1.0), and among
   those the one nearest where the key moment sits in Audio's segment wins, so
   the music stays as close as possible to the segment Audio picked.
2. The key moment of the music: the first drop inside the ad segment Audio
   picked, otherwise its strongest downbeat (the one whose second has the most
   energy), otherwise the segment start.
3. The track is cut so the key moment lands on the biggest scene change and the
   music runs exactly as long as the ad: from `key - scene` to that plus the
   ad's length. Before the track starts there is silence. Short fades as in
   adcuts.py.
4. The ad's picture is copied as it is (same resolution, frames and length);
   its own sound is replaced.

Without an ad video nothing is synced: `sync_to_ad` returns None.

CLI:
    python -m offbeat_render.adsync analysis.json track.mp3 ad.mp4 \
        --start 34.4 --end 64.8 -o synced.mp4
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from offbeat_render.adcuts import FADE_IN, FADE_OUT
from offbeat_render.ffmpeg import ffmpeg_exe

MIN_SCENE = 0.1  # scene score (0-1) from which a frame counts as a scene change
TIE = 0.9  # a change scoring this share of the top score counts as the biggest too
SCAN_WIDTH = 160  # the ad is scored at this width: same cuts, far faster
_FRAME = re.compile(r"pts_time:(\S+)")
_SCORE = re.compile(r"lavfi\.scene_score=(\S+)")


def probe_video(path: Path) -> dict:
    """width, height, frame rate and duration of a video."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-of", "json"]
        + ["-show_entries", "stream=width,height,avg_frame_rate:format=duration", str(path)],
        capture_output=True,
        text=True,
    )
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {path}: {out.stderr.strip()}")
    info = json.loads(out.stdout)
    if not info.get("streams"):
        raise ValueError(f"no video stream in {path}")
    s = info["streams"][0]
    num, _, den = s.get("avg_frame_rate", "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0.0
    return {
        "width": s["width"],
        "height": s["height"],
        "fps": fps,
        "duration": float(info["format"]["duration"]),
    }


def scene_changes(ad: Path, min_score: float = MIN_SCENE) -> list[dict]:
    """[{at, score}] for every frame of `ad` that starts a new scene, in time order."""
    vf = f"scale={SCAN_WIDTH}:-2,select='gte(scene\\,0)',metadata=print:file=-"
    cmd = [ffmpeg_exe(), "-hide_banner", "-nostats", "-i", str(ad), "-vf", vf, "-an"]
    proc = subprocess.run([*cmd, "-f", "null", "-"], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"scene detection failed on {ad}: {proc.stderr.strip()[-2000:]}")
    changes, at = [], None
    for line in proc.stdout.splitlines():
        if m := _FRAME.search(line):
            at = float(m.group(1))
        elif (m := _SCORE.search(line)) and at is not None:
            score = float(m.group(1))
            if score >= min_score and at > 0:
                changes.append({"at": round(at, 3), "score": round(score, 4)})
    return changes


def pick_scene(changes: list[dict], want: float) -> dict | None:
    """The biggest change; on a (near) tie the one closest to `want` seconds into the ad."""
    if not changes:
        return None
    top = max(c["score"] for c in changes)
    biggest = [c for c in changes if c["score"] >= TIE * top]
    return min(biggest, key=lambda c: (abs(c["at"] - want), c["at"]))


def key_moment(analysis: dict, start: float, end: float) -> tuple[float, str]:
    """(track time, kind) of the moment that should land on the ad's big cut."""
    drops = sorted(float(d) for d in analysis.get("drops") or [] if start <= float(d) < end)
    if drops:
        return drops[0], "drop"
    energy = {int(e["sec"]): float(e["energy"]) for e in analysis.get("energy_per_sec") or []}
    bars = [float(b) for b in analysis.get("downbeats") or [] if start <= float(b) < end]
    if bars and energy:
        best = max(bars, key=lambda b: (energy.get(int(b), 0.0), -b))
        return best, "downbeat"
    return (bars[0] if bars else start), "start"


def sync_command(ad: Path, track: Path, audio_start: float, length: float, out: Path) -> list[str]:
    """ffmpeg command: `ad`'s picture as it is, with track[audio_start:+length] as its sound.

    A negative `audio_start` means that much silence before the track starts.
    """
    lead = max(0.0, -audio_start)
    a = max(0.0, audio_start)
    fade_in, fade_out = min(FADE_IN, length / 4), min(FADE_OUT, length / 4)
    af = f"atrim=start={a:.6f}:end={a + length - lead:.6f},asetpts=PTS-STARTPTS"
    if lead > 0:
        af += f",adelay={lead * 1000:.3f}:all=1"
    af += (
        f",apad,atrim=end={length:.6f},afade=t=in:st={lead:.6f}:d={fade_in:.6f}"
        f",afade=t=out:st={length - fade_out:.6f}:d={fade_out:.6f}"
    )
    return [
        ffmpeg_exe(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(ad),
        "-i",
        str(track),
        "-filter_complex",
        f"[1:a]{af}[a]",
        "-map",
        "0:v:0",
        "-map",
        "[a]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-t",
        f"{length:.6f}",
        "-movflags",
        "+faststart",
        str(out),
    ]


def sync_to_ad(
    analysis: dict,
    track: Path,
    segment: dict | tuple[float, float],
    ad: Path | None,
    out: Path,
) -> dict | None:
    """Lay the music under `ad` so its key moment in `segment` hits the biggest scene change.

    `segment` is Audio's {start, end} for the ad length (track seconds). Returns
    {path, scene_at, scene_score, key_at, key, audio_start, duration_sec}, or
    None without an ad. An ad without any scene change gets the key moment at
    its start.
    """
    if ad is None:
        return None
    ad, track, out = Path(ad), Path(track), Path(out)
    start, end = (segment["start"], segment["end"]) if isinstance(segment, dict) else segment
    key_at, key = key_moment(analysis, float(start), float(end))
    video = probe_video(ad)
    big = pick_scene(scene_changes(ad), key_at - float(start))
    scene_at = big["at"] if big else 0.0
    audio_start = round(key_at - scene_at, 6)
    out.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        sync_command(ad, track, audio_start, video["duration"], out),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed syncing to {ad}: {proc.stderr.strip()[-2000:]}")
    return {
        "path": str(out),
        "scene_at": scene_at,
        "scene_score": big["score"] if big else None,
        "key_at": key_at,
        "key": key,
        "audio_start": audio_start,
        "duration_sec": round(video["duration"], 3),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="offbeat_render.adsync",
        description="Put the track under a brand's ad, its drop on the ad's biggest cut.",
    )
    p.add_argument("analysis", type=Path, help="audio_analysis JSON")
    p.add_argument("track", type=Path, help="track (.mp3 / .wav)")
    p.add_argument("ad", type=Path, help="the brand's ad video")
    p.add_argument("--start", type=float, required=True, help="segment start (track seconds)")
    p.add_argument("--end", type=float, required=True, help="segment end (track seconds)")
    p.add_argument("-o", "--out", type=Path, required=True, help="output MP4")
    args = p.parse_args(argv)
    for f in (args.analysis, args.track, args.ad):
        if not f.is_file():
            p.error(f"file not found: {f}")
    try:
        result = sync_to_ad(
            json.loads(args.analysis.read_text()),
            args.track,
            (args.start, args.end),
            args.ad,
            args.out,
        )
    except (ValueError, RuntimeError) as e:
        sys.stderr.write(f"{e}\n")
        return 1
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
