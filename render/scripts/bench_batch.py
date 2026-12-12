"""Time a full 10-clip batch on this machine.

    uv run python scripts/bench_batch.py [--workers N] [--keep DIR]

Builds a fake job (3 min track, 12 MP photos, one 1080p video, 124 bpm grid),
renders the default batch and prints per-clip and total render time.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from offbeat_render.batch import render_batch  # noqa: E402

MOCK = Path(__file__).resolve().parents[2] / "contracts/mocks/audio_analysis.mock.json"
FF = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]


def make_assets(d: Path) -> tuple[dict, Path, list[Path]]:
    audio = d / "track.wav"
    subprocess.run(
        [*FF, "-f", "lavfi", "-i", "sine=frequency=220:duration=182", str(audio)], check=True
    )
    media = []
    for i, hue in enumerate([0, 60, 120, 180, 240, 300]):
        p = d / f"photo{i}.jpg"
        src = f"testsrc2=s=4032x3024,hue=h={hue}"
        subprocess.run(
            [*FF, "-f", "lavfi", "-i", src, "-frames:v", "1", "-q:v", "3", str(p)], check=True
        )
        media.append(p)
    video = d / "bts.mp4"
    src = "testsrc2=s=1920x1080:r=30:d=6"
    subprocess.run(
        [*FF, "-f", "lavfi", "-i", src, "-c:v", "libx264", "-preset", "ultrafast", str(video)],
        check=True,
    )
    media.append(video)

    beat = 60 / 124
    beats = [round(0.48 + i * beat, 3) for i in range(int(180 / beat))]
    analysis = json.loads(MOCK.read_text())
    analysis.update(duration_sec=182.0, beats=beats, downbeats=beats[::4])
    return analysis, audio, media


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int)
    parser.add_argument("--keep", type=Path, help="keep assets and clips in this directory")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="offbeat_bench_") as tmp:
        d = args.keep or Path(tmp)
        d.mkdir(parents=True, exist_ok=True)
        analysis, audio, media = make_assets(d)
        result = render_batch(analysis, audio, media, d / "clips", workers=args.workers)
    for c in result["clips"]:
        length = c.get("duration_sec", "-")
        print(f"{c['name']:<22} {length:>6}s  {c['render_sec']:>6}s  {c.get('error', '')}")
    print({k: v for k, v in result.items() if k != "clips"})
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
