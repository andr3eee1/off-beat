"""Every job's own log: `api.log` in its folder, next to the service log.

`with about(job):` sends what this package logs to the api.log of that job. Threads started
from there need `carry` around the function they run. Lines of INFO and up are kept, also on
stderr, where systemd or the terminal shows them.

`hide` takes the secrets out of a text. Every log line goes through it, and so does every file
before an admin sees it.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .demo import REPO_ROOT, parse_env_file

NAME = "api.log"
HIDDEN = "[hidden]"

# Settings whose value is a secret, and the ones in .env that are not.
SECRET = re.compile(r"KEY|TOKEN|SECRET|PASSW|INVITE|COOKIE|CREDENTIAL|DATABASE_URL", re.I)
PLAIN = re.compile(r"STORAGE_DIR|API_URL|NEXT_PUBLIC_\w+|OFFBEAT_\w+|CORS_ORIGINS|MOCK_CLIPS_DIR")
SHORTEST = 6  # a shorter value would also hide ordinary words and numbers
# Keys and sessions that are not in our settings, such as one in an error of another service.
SHAPES = re.compile(
    r"AIza[\w-]{30,}|\bsk-[\w-]{16,}|\bhf_\w{16,}|\bgh[pousr]_\w{16,}"
    r"|(?<=offbeat_session=)[^\s;\"']+|(?<=Bearer )[\w.~+/=-]{8,}|(?<=://)[^\s/:@]*:[^\s/@]+(?=@)"
)

_job: ContextVar[tuple[str, Path] | None] = ContextVar("job", default=None)


# -- secrets -----------------------------------------------------------------------------


@lru_cache(maxsize=4)
def _read_env_file(path: Path, changed: int) -> dict[str, str]:
    return parse_env_file(path.read_text(encoding="utf-8", errors="replace"))


def env_file() -> dict[str, str]:
    path = REPO_ROOT / ".env"
    try:
        return _read_env_file(path, path.stat().st_mtime_ns)
    except OSError:
        return {}


def secrets() -> list[str]:
    """Every secret this server knows, the longest first."""
    found = {v for name, v in os.environ.items() if SECRET.search(name)}
    found |= {v for k, v in env_file().items() if SECRET.search(k) or not PLAIN.fullmatch(k)}
    for value in list(found):
        try:
            password = urlsplit(value).password if "://" in value else None
        except ValueError:
            continue
        if password:
            found |= {password, unquote(password)}
    return sorted((v for v in found if len(v) >= SHORTEST), key=len, reverse=True)


def hide(text: str) -> str:
    for value in secrets():
        text = text.replace(value, HIDDEN)
    return SHAPES.sub(HIDDEN, text)


def env_without_secrets() -> dict[str, str]:
    """For the audio and render commands: what they do not know they cannot print. Downloading
    models and packages may need its own tokens, so those stay."""
    keep = re.compile(r"(HF|HUGGING|UV)_")
    ours = {n for n in env_file() if not PLAIN.fullmatch(n)}
    return {
        name: value
        for name, value in os.environ.items()
        if keep.match(name) or not (name in ours or SECRET.search(name))
    }


# -- the logs ----------------------------------------------------------------------------


@contextmanager
def about(job) -> Iterator[None]:
    """What is logged in here is about `job` (anything with an `id` and a `dir`)."""
    token = _job.set((job.id, job.dir / NAME))
    try:
        yield
    finally:
        _job.reset(token)


def carry(work: Callable) -> Callable:
    """`work`, still about the same job when another thread runs it."""
    job = _job.get()

    def run(*args, **kwargs):
        token = _job.set(job)
        try:
            return work(*args, **kwargs)
        finally:
            _job.reset(token)

    return run


class Lines(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        at = datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds")
        where = record.name.rpartition(".")[2]
        text = super().format(record)
        return hide(f"{at.replace('+00:00', 'Z')} {record.levelname} {where}: {text}")


class ServiceLines(Lines):
    """Says which job a line is about, since they are all in one log."""

    def format(self, record: logging.LogRecord) -> str:
        job, line = _job.get(), super().format(record)
        return line if job is None or job[0] in line else f"{job[0]}: {line}"


class JobHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        job = _job.get()
        if job is None:
            return
        try:
            line = self.format(record)
            with open(job[1], "a", encoding="utf-8", errors="replace") as f:
                f.write(line + "\n")
        except OSError:  # a full disk, or the job was deleted: the service log has it
            pass
        except Exception:
            self.handleError(record)


class ServiceHandler(logging.StreamHandler):
    """Writes to whatever stderr is now, like Python does without any handler."""

    def __init__(self) -> None:
        logging.Handler.__init__(self)

    @property
    def stream(self):
        return sys.stderr


def install() -> None:
    package = logging.getLogger(__package__)
    if any(isinstance(h, JobHandler) for h in package.handlers):
        return
    package.setLevel(logging.INFO)
    for handler, lines in ((JobHandler(), Lines()), (ServiceHandler(), ServiceLines())):
        handler.setFormatter(lines)
        package.addHandler(handler)


install()
