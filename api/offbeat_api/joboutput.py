"""The files a job made, for the admin dashboard: see "Job output" in contracts/api.md.

`find` is the list of what may be seen. A name that is not in it does not exist, so a request
never becomes a path.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .joblog import hide

MAX_TEXT = 5 * 1024 * 1024  # bytes

# kind -> where in the folder of a job, and in the one of each attempt after a restart
FILES = {
    "log": ("api.log", "audio.log", "render.log", "tracks/*/*.log"),
    "output": ("audio.out", "render.out", "tracks/*/*.out", "analysis.json", "media_tags.json"),
    "record": ("job.json", "match.json"),
    "media": ("input/*", "ad.*", "framed/views/*.mp4"),
}
MEDIA_TYPES = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


@dataclass
class Output:
    name: str
    kind: str
    path: Path

    @property
    def media_type(self) -> str:
        return MEDIA_TYPES.get(self.path.suffix.lower(), "application/octet-stream")


def find(folder: Path) -> list[Output]:
    """Everything an admin may see of a job, logs first and then by name."""
    found = []
    for kind, patterns in FILES.items():
        of_kind = {}
        for pattern in patterns:
            for path in (*folder.glob(pattern), *folder.glob(f"attempt_*/{pattern}")):
                real = path.resolve()
                if path.is_file() and real.is_relative_to(folder.resolve()):
                    name = path.relative_to(folder).as_posix()
                    of_kind[name] = Output(name, kind, path)
        found += [of_kind[name] for name in sorted(of_kind)]
    return found


def describe(outputs: list[Output]) -> list[dict]:
    files = []
    for output in outputs:
        try:
            stat = output.path.stat()
        except OSError:  # deleted meanwhile
            continue
        at = datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(timespec="milliseconds")
        files.append(
            {
                "name": output.name,
                "kind": output.kind,
                "size_bytes": stat.st_size,
                "modified_at": at.replace("+00:00", "Z"),
            }
        )
    return files


def read_text(path: Path, tail: int | None = None) -> str:
    """The text without secrets: all of it or the last `tail` lines, at most MAX_TEXT bytes."""
    with open(path, "rb") as f:
        size = f.seek(0, 2)
        f.seek(max(0, size - MAX_TEXT))
        text = f.read(MAX_TEXT).decode("utf-8", errors="replace").replace("\r\n", "\n")
    cut = size > MAX_TEXT
    if cut:  # from the next full line, so no half of a secret is left at the start
        text = text.partition("\n")[2]
    lines = hide(text).splitlines(keepends=True)
    if tail is not None and tail <= len(lines):
        return "".join(lines[-tail:])
    note = f"[truncated: only the end of this file, which has {size} bytes]\n"
    return (note if cut else "") + "".join(lines)
