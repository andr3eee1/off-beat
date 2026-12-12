"""HTTP endpoints from contracts/api.md.

For now every job runs on the mock pipeline (see mock.py). Clip files come
from a folder of sample .mp4 files, since media is never committed: drop a
few into `api/mock-clips/` or point MOCK_CLIPS_DIR at a folder.

Run: `uv run uvicorn offbeat_api.main:app --reload --port 8000` inside `api/`.
"""

from __future__ import annotations

import io
import json
import os
import re
import zipfile
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response

from . import mock

AUDIO_EXTS = {".mp3", ".wav"}
MEDIA_EXTS = {".jpg", ".jpeg", ".png", ".mp4", ".mov"}

app = FastAPI(title="Off Beat API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",")],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Content-Range", "Content-Length", "Accept-Ranges", "Content-Disposition"],
)

store = mock.MockStore()


def clips_dir() -> Path:
    default = Path(__file__).resolve().parents[1] / "mock-clips"
    return Path(os.environ.get("MOCK_CLIPS_DIR") or default)


def sample_files() -> list[Path]:
    folder = clips_dir()
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.suffix.lower() == ".mp4")


def sample_for(clip_id: str, samples: list[Path]) -> Path:
    m = re.search(r"(\d+)$", clip_id)
    n = max(1, int(m.group(1))) if m else 1
    return samples[(n - 1) % len(samples)]


def ext(upload: UploadFile) -> str:
    return Path(upload.filename or "").suffix.lower()


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.post("/jobs", status_code=202)
def create_job(
    audio: Annotated[UploadFile | None, File()] = None,
    media: Annotated[list[UploadFile] | None, File()] = None,
    artist_name: Annotated[str | None, Form()] = None,
    track_title: Annotated[str | None, Form()] = None,
) -> dict:
    if audio is None or not audio.filename:
        raise HTTPException(422, "audio file is required")
    if ext(audio) not in AUDIO_EXTS:
        raise HTTPException(422, f"audio must be one of {sorted(AUDIO_EXTS)}")
    media = [m for m in media or [] if m.filename]
    if not media:
        raise HTTPException(422, "at least one media file is required")
    bad = [m.filename for m in media if ext(m) not in MEDIA_EXTS]
    if bad:
        raise HTTPException(422, f"unsupported media files: {bad}")

    job = store.create(
        artist_name=artist_name,
        track_title=track_title,
        files=[audio.filename, *(m.filename for m in media)],
    )
    return mock.job_status(job)


def get_or_404(job_id: str) -> mock.MockJob:
    job = store.get(job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return job


@app.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    return mock.job_status(get_or_404(job_id))


@app.get("/clips/{clip_id}")
def get_clip(clip_id: str) -> Response:
    samples = sample_files()
    if not samples:
        return JSONResponse(
            {"detail": f"no sample clips: add .mp4 files to {clips_dir()}"}, status_code=404
        )
    # FileResponse answers Range requests with 206, so the grid can seek.
    return FileResponse(
        sample_for(clip_id, samples),
        media_type="video/mp4",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/jobs/{job_id}/export")
def export_job(job_id: str) -> Response:
    status = mock.job_status(get_or_404(job_id))
    if status["status"] != "done":
        raise HTTPException(409, "job is not done yet")

    samples = sample_files()
    buf = io.BytesIO()
    # Stored, not deflated: mp4 does not shrink and this keeps export fast.
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for clip in status["clips"]:
            if samples:
                zf.write(sample_for(clip["id"], samples), f"{clip['id']}.mp4")
        copy = {
            "job_id": status["id"],
            "clips": [
                {
                    "id": c["id"],
                    "file": f"{c['id']}.mp4" if samples else None,
                    "template": c["template"],
                    "duration_sec": c["duration_sec"],
                    "caption": c["caption"],
                    "hashtags": c["hashtags"],
                }
                for c in status["clips"]
            ],
            "calendar": status.get("calendar") or [],
        }
        zf.writestr("copy_and_calendar.json", json.dumps(copy, indent=2))

    return Response(
        buf.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="off-beat-{status["id"]}.zip"',
            "Cache-Control": "no-store",
        },
    )
