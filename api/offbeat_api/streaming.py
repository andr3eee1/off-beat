"""Answers with a media file that a browser can play and seek."""

from __future__ import annotations

from pathlib import Path

from fastapi import Request
from fastapi.responses import FileResponse, Response


def stream_media(request: Request, path: Path, media_type: str = "video/mp4") -> Response:
    """Serve a file so a grid of videos can play and loop without stalling.

    FileResponse answers Range (206, multi-range, 416) and If-Range. On top of
    that the browser may keep the bytes: "no-cache" lets it reuse them after a
    cheap revalidation, which If-None-Match answers here with 304.
    """
    res = FileResponse(
        path,
        media_type=media_type,
        stat_result=path.stat(),
        headers={"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"},
    )
    etag = res.headers["etag"]
    wanted = [t.strip() for t in request.headers.get("if-none-match", "").split(",")]
    if etag in wanted or "*" in wanted:
        keep = ("etag", "last-modified", "cache-control", "accept-ranges")
        return Response(status_code=304, headers={k: res.headers[k] for k in keep})
    return res
