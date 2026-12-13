"""HTTP endpoints from contracts/api.md.

Jobs run on the real pipeline (pipeline.py: audio analysis, render, copy).
With OFFBEAT_PIPELINE=mock they run on the mock pipeline instead (mock.py),
which needs no ffmpeg or models. Mock clip files come from a folder of sample
.mp4 files, since media is never committed: drop a few into `api/mock-clips/`
or point MOCK_CLIPS_DIR at a folder.

Run: `uv run uvicorn offbeat_api.main:app --reload --port 8000` inside `api/`.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import signal
import threading
import time
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import cv2
import numpy as np
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response

from . import (
    account_routes,
    accounts,
    admin_jobs,
    admin_routes,
    auth_routes,
    brand,
    matching,
    mock,
    mock_admin,
    mock_brand,
    pipeline,
)
from .accounts import AdminError
from .jobstore import feed

log = logging.getLogger(__name__)

AUDIO_EXTS = {".mp3", ".wav"}
MEDIA_EXTS = {".jpg", ".jpeg", ".png", ".mp4", ".mov"}
POSTER_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
AD_EXTS = {".mp4", ".mov"}
MAX_BRIEF = 2000  # characters
MAX_AD_MB = 200


@asynccontextmanager
async def lifespan(_: FastAPI):
    feed.closed = False
    close_streams_on_exit()
    if not use_mock():
        threading.Thread(target=matching.warm_up, name="warm-up", daemon=True).start()
        threading.Thread(target=prepare_accounts, name="accounts", daemon=True).start()
    yield


def close_streams_on_exit() -> None:
    """End the dashboard's live streams when the server is told to stop. It waits for open
    requests before it does, and these never end by themselves."""
    if threading.current_thread() is not threading.main_thread():
        return
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        number = getattr(signal, name, None)
        before = signal.getsignal(number) if number is not None else None
        if not callable(before):
            continue

        def stop(number, frame, before=before):
            feed.close()
            before(number, frame)

        signal.signal(number, stop)


app = FastAPI(title="Off Beat API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",")],
    allow_methods=["GET", "HEAD", "POST", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=[
        "Content-Range",
        "Content-Length",
        "Accept-Ranges",
        "Content-Disposition",
        "ETag",
    ],
)

app.include_router(auth_routes.auth)
app.include_router(account_routes.account)
app.include_router(admin_routes.dashboard)

store = mock.MockStore()
mock_matches = mock_brand.MockMatches()
_matches: brand.Matches | None = None
_runner: pipeline.Pipeline | None = None
_runner_lock = threading.Lock()
_accounts: accounts.Accounts | None = None
_accounts_lock = threading.Lock()
_accounts_down_until = 0.0


def use_mock() -> bool:
    return os.environ.get("OFFBEAT_PIPELINE", "real").lower() == "mock"


def runner() -> pipeline.Pipeline:
    """The real pipeline, created on first use so mock mode never touches storage."""
    global _runner
    with _runner_lock:  # requests run in threads, and two runners would load jobs twice
        if _runner is None:
            _runner = pipeline.Pipeline()
        return _runner


def matches() -> brand.Matches:
    """The real SyncScout matches, created on first use like `runner`."""
    global _matches
    with _runner_lock:
        if _matches is None:
            _matches = brand.Matches()
        return _matches


def admin_accounts() -> accounts.Accounts:
    """The accounts database. If it does not answer only accounts are down, and it is
    tried again later."""
    global _accounts, _accounts_down_until
    with _accounts_lock:
        if _accounts is None:
            if time.monotonic() < _accounts_down_until:
                raise accounts.no_database()
            try:
                _accounts = accounts.Accounts()
            except Exception as e:
                # not the message: it can have the address of the database
                log.error("the accounts database cannot be used: %s", type(e).__name__)
                _accounts_down_until = time.monotonic() + accounts.DOWN_FOR
                raise accounts.no_database() from None
        return _accounts


def prepare_accounts() -> None:
    try:
        admin_accounts()
    except AdminError:
        pass  # logged, and tried again when someone logs in


def admin_backend() -> auth_routes.Backend:
    if use_mock():
        return mock_admin.backend()
    return auth_routes.Backend(admin_accounts(), admin_jobs.AdminJobs(runner(), matches()))


app.state.admin_backend = admin_backend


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


def is_image(upload: UploadFile) -> bool:
    data = np.frombuffer(upload.file.read(), np.uint8)
    upload.file.seek(0)
    try:
        return len(data) > 0 and cv2.imdecode(data, cv2.IMREAD_REDUCED_GRAYSCALE_8) is not None
    except cv2.error:
        return False


@app.exception_handler(AdminError)
def admin_error(_: Request, e: AdminError) -> Response:
    return JSONResponse({"error": e.error, "code": e.code}, e.status, e.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, e: RequestValidationError) -> Response:
    """Accounts have their own error format; everything else keeps FastAPI's."""
    if not request.url.path.startswith(("/auth/", "/account", "/admin/")):
        return await request_validation_exception_handler(request, e)
    first = e.errors()[0]
    field = ".".join(str(p) for p in first["loc"][1:])
    error = f"{field}: {first['msg']}" if field else first["msg"]
    return JSONResponse({"error": error, "code": "invalid_input"}, 422)


@app.get("/health")
def health() -> dict:
    return {"ok": True}


def sender(token: auth_routes.Token = None) -> dict | None:
    """The account a job is sent from, as {id, email}. None without a login that works, also
    while the database is down: sending a job never depends on the accounts."""
    if not token:
        return None
    try:
        people = mock_admin.backend().accounts if use_mock() else admin_accounts()
        user, _ = people.session_user(token)
    except AdminError:
        return None
    return {"id": user["id"], "email": user["email"]}


Sender = Annotated[dict | None, Depends(sender)]


@app.post("/jobs", status_code=202)
def create_job(
    audio: Annotated[UploadFile | None, File()] = None,
    media: Annotated[list[UploadFile] | None, File()] = None,
    artist_name: Annotated[str | None, Form()] = None,
    track_title: Annotated[str | None, Form()] = None,
    poster: Annotated[UploadFile | None, File()] = None,
    subtitles: Annotated[bool, Form()] = True,
    owner: Sender = None,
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
    poster = poster if poster is not None and poster.filename else None
    if poster:
        if ext(poster) not in POSTER_EXTS:
            raise HTTPException(422, f"poster must be one of {sorted(POSTER_EXTS)}")
        if not is_image(poster):  # or every clip of the job would fail on it
            raise HTTPException(422, "the poster is not an image that can be opened")

    if not use_mock():
        job = runner().create(
            (audio.filename, audio.file),
            [(m.filename, m.file) for m in media],
            artist_name=artist_name,
            track_title=track_title,
            poster=(poster.filename, poster.file) if poster else None,
            subtitles=subtitles,
            owner=owner,
        )
        return runner().status(job)

    job = store.create(
        artist_name=artist_name,
        track_title=track_title,
        files=[audio.filename, *(m.filename for m in media)],
    )
    if owner:
        mock_admin.backend().jobs.send(owner, job)
    return mock.job_status(job)


def status_or_404(job_id: str) -> dict:
    if not use_mock():
        job = runner().get(job_id)
        if job is None:
            raise HTTPException(404, "job not found")
        return runner().status(job)
    if job := store.get(job_id):
        return mock.job_status(job)
    made_up = mock_admin.backend().jobs.public_status(job_id)
    if made_up is None:
        raise HTTPException(404, "job not found")
    return made_up


@app.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    return status_or_404(job_id)


def clip_file(clip_id: str) -> Path | None:
    if not use_mock():
        return runner().clip_path(clip_id)
    samples = sample_files()
    return sample_for(clip_id, samples) if samples else None


def stream_mp4(request: Request, path: Path) -> Response:
    """Serve an mp4 so a grid of videos can play and loop without stalling.

    FileResponse answers Range (206, multi-range, 416) and If-Range. On top of
    that the browser may keep the bytes: "no-cache" lets it reuse them after a
    cheap revalidation, which If-None-Match answers here with 304.
    """
    res = FileResponse(
        path,
        media_type="video/mp4",
        stat_result=path.stat(),
        headers={"Cache-Control": "no-cache"},
    )
    etag = res.headers["etag"]
    wanted = [t.strip() for t in request.headers.get("if-none-match", "").split(",")]
    if etag in wanted or "*" in wanted:
        keep = ("etag", "last-modified", "cache-control", "accept-ranges")
        return Response(status_code=304, headers={k: res.headers[k] for k in keep})
    return res


@app.api_route("/clips/{clip_id}", methods=["GET", "HEAD"])
def get_clip(clip_id: str, request: Request) -> Response:
    path = clip_file(clip_id)
    if path is None or not path.is_file():
        detail = "clip not found"
        if use_mock():
            detail = f"no sample clips: add .mp4 files to {clips_dir()}"
        return JSONResponse({"detail": detail}, status_code=404)
    return stream_mp4(request, path)


@app.get("/jobs/{job_id}/export")
def export_job(job_id: str) -> Response:
    status = status_or_404(job_id)
    if status["status"] != "done":
        raise HTTPException(409, "job is not done yet")

    files = {c["id"]: clip_file(c["id"]) for c in status["clips"]}
    buf = io.BytesIO()
    # Stored, not deflated: mp4 does not shrink and this keeps export fast.
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for clip_id, path in files.items():
            if path is not None:
                zf.write(path, f"{clip_id}.mp4")
        copy = {
            "job_id": status["id"],
            "clips": [
                {
                    "id": c["id"],
                    "file": f"{c['id']}.mp4" if files[c["id"]] else None,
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


# -- brand matches (SyncScout) -------------------------------------------------


def match_or_404(match_id: str) -> mock_brand.MockMatch | brand.Match:
    match = mock_matches.get(match_id) if use_mock() else matches().get(match_id)
    if match is None:
        raise HTTPException(404, "match not found")
    return match


@app.post("/brand/matches", status_code=202)
def create_match(
    brief: Annotated[str | None, Form()] = None,
    length: Annotated[str | None, Form()] = None,
    ad_video: Annotated[UploadFile | None, File()] = None,
    owner: Sender = None,
) -> dict:
    brief = (brief or "").strip()
    if not brief:
        raise HTTPException(422, "brief is required")
    if len(brief) > MAX_BRIEF:
        raise HTTPException(422, f"brief must be at most {MAX_BRIEF} characters")
    if length not in {str(n) for n in mock_brand.LENGTHS}:
        raise HTTPException(422, "length must be 30, 15 or 6")
    has_ad = ad_video is not None and bool(ad_video.filename)
    if has_ad and ext(ad_video) not in AD_EXTS:
        raise HTTPException(422, f"ad_video must be one of {sorted(AD_EXTS)}")
    if has_ad and not 0 < (ad_video.size or 0) <= MAX_AD_MB * 1024 * 1024:
        raise HTTPException(422, f"ad_video must be a file of at most {MAX_AD_MB} MB")
    if use_mock():
        match = mock_matches.create(int(length), has_ad, brief)
        if owner:
            mock_admin.backend().jobs.send(owner, match)
        return {"match_id": match.id}
    ad = (ad_video.filename, ad_video.file) if has_ad else None
    return {"match_id": matches().create(brief, int(length), ad, owner).id}


@app.get("/brand/matches/{match_id}")
def get_match(match_id: str) -> dict:
    match = match_or_404(match_id)
    return mock_brand.match_status(match) if use_mock() else matches().status(match)


@app.api_route("/brand/matches/{match_id}/tracks/{track_id}/cuts/{length}", methods=["GET", "HEAD"])
def get_cut(match_id: str, track_id: str, length: str) -> Response:
    match = match_or_404(match_id)
    if not use_mock():
        path = matches().cut_path(match, track_id, length)
        if path is None or not path.is_file():
            raise HTTPException(404, "cut not found")
        return FileResponse(path, media_type="audio/mpeg")
    track = mock_brand.find_track(match, track_id)
    if track is None or length not in track["cuts"]:
        raise HTTPException(404, "cut not found")
    return FileResponse(mock_brand.tone(int(length)), media_type="audio/wav")


@app.api_route("/brand/matches/{match_id}/tracks/{track_id}/video", methods=["GET", "HEAD"])
def get_synced_video(match_id: str, track_id: str, request: Request) -> Response:
    match = match_or_404(match_id)
    if not use_mock():
        path = matches().video_path(match, track_id)
        if path is None or not path.is_file():
            raise HTTPException(404, "synced video not found")
        return stream_mp4(request, path)
    track = mock_brand.find_track(match, track_id)
    if track is None or not track["synced_video_url"]:
        raise HTTPException(404, "synced video not found")
    samples = sample_files()
    if not samples:
        raise HTTPException(404, f"no sample clips: add .mp4 files to {clips_dir()}")
    return stream_mp4(request, samples[0])
