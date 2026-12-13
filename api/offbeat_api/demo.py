"""Start the whole Off Beat stack for the demo with one command.

    uv run --directory api python -m offbeat_api.demo            # real pipeline
    uv run --directory api python -m offbeat_api.demo --mock     # fallback: sample clips
    uv run --directory api python -m offbeat_api.demo --check    # start, check, stop

What it does:
1. Loads `.env` from the repo root (values already set in the shell win).
2. Checks the tools: uv, node, pnpm (or corepack / npx), ffmpeg (not for --mock).
3. Installs every area (`uv sync` in audio, render and api, `pnpm install` and
   `pnpm build` in web), unless --skip-setup.
4. Starts the API (uvicorn) and the web app (next start, or next dev with --dev),
   waits until both answer, and prints the URL to open.
5. Stops both when one of them dies or on Ctrl+C.
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WINDOWS = os.name == "nt"
PNPM_VERSION = "9.15.9"


def log(msg: str) -> None:
    print(f"[demo] {msg}", flush=True)


class DemoError(RuntimeError):
    pass


# -- settings ----------------------------------------------------------------


def parse_env_file(text: str) -> dict[str, str]:
    """KEY=VALUE lines; blank lines, comments and an `export ` prefix are fine."""
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key:
            values[key] = value
    return values


def build_env(base: Mapping[str, str], dotenv: Mapping[str, str], args) -> dict[str, str]:
    """Environment for every child process."""
    env = {k: v for k, v in dotenv.items() if v != ""}
    env.update(base)  # the shell wins over .env
    # Each area has its own venv; don't let this one leak into their uv calls.
    env.pop("VIRTUAL_ENV", None)
    storage = Path(env.get("STORAGE_DIR") or "storage")
    if not storage.is_absolute():
        storage = REPO_ROOT / storage
    env["STORAGE_DIR"] = str(storage.resolve())
    if args.mock:
        env["OFFBEAT_PIPELINE"] = "mock"
    api_url = f"http://localhost:{args.api_port}"
    if args.public_host:
        api_url = f"http://{args.public_host}:{args.api_port}"
    # The browser calls the API directly; next bakes this in at build time.
    if args.public_host or not env.get("NEXT_PUBLIC_API_URL"):
        env["NEXT_PUBLIC_API_URL"] = api_url
    # Logged in, the pages call the API through the web app.
    env["BACKEND_URL"] = f"http://127.0.0.1:{args.api_port}"
    env.setdefault("PYTHONUNBUFFERED", "1")
    return env


# -- tools -------------------------------------------------------------------


def find_pnpm(which=None) -> list[str] | None:
    which = which or shutil.which
    if pnpm := which("pnpm"):
        return [pnpm]
    if corepack := which("corepack"):
        return [corepack, "pnpm"]
    if npx := which("npx"):
        return [npx, "--yes", f"pnpm@{PNPM_VERSION}"]
    return None


def check_tools(env: Mapping[str, str], mock: bool, which=None) -> dict[str, list[str]]:
    """Paths of the tools we need, or DemoError listing everything that is missing."""
    which = which or shutil.which
    missing = []
    uv = env.get("OFFBEAT_UV") or which("uv")
    if not uv:
        missing.append("uv (https://docs.astral.sh/uv/)")
    if not which("node"):
        missing.append("node 20+")
    pnpm = find_pnpm(which)
    if not pnpm:
        missing.append("pnpm (or corepack / npx from node)")
    if not mock and not which("ffmpeg"):
        missing.append("ffmpeg (or run with --mock)")
    if missing:
        raise DemoError("missing tools: " + ", ".join(missing))
    return {"uv": [uv], "pnpm": pnpm}


def port_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex((host, port)) != 0


# -- commands ----------------------------------------------------------------


def has_catalogue(env: Mapping[str, str]) -> bool:
    """Whether SyncScout has songs here. Only then its model is worth the download."""
    storage = Path(env.get("STORAGE_DIR") or REPO_ROOT / "storage")
    return (storage / "catalogue" / "catalogue.json").is_file()


def setup_steps(tools: dict[str, list[str]], env: Mapping[str, str], dev: bool):
    """(label, cmd, cwd) for every install / build step."""
    uv, pnpm = tools["uv"], tools["pnpm"]
    lyrics = env.get("OFFBEAT_LYRICS", "1") not in ("0", "false", "no")
    steps = [
        (
            "api: uv sync",
            [*uv, "sync", *(["--extra", "vibe"] if has_catalogue(env) else [])],
            REPO_ROOT / "api",
        ),
        (
            "audio: uv sync",
            [*uv, "sync", *(["--extra", "lyrics"] if lyrics else [])],
            REPO_ROOT / "audio",
        ),
        ("render: uv sync", [*uv, "sync"], REPO_ROOT / "render"),
        ("web: pnpm install", [*pnpm, "install", "--frozen-lockfile"], REPO_ROOT / "web"),
    ]
    if not dev:
        steps.append(("web: pnpm build", [*pnpm, "build"], REPO_ROOT / "web"))
    return steps


def api_cmd(tools: dict[str, list[str]], host: str, port: int) -> list[str]:
    uv = tools["uv"]
    return [*uv, "run", "--directory", str(REPO_ROOT / "api"), "uvicorn"] + [
        "offbeat_api.main:app",
        "--host",
        host,
        "--port",
        str(port),
    ]


def web_cmd(tools: dict[str, list[str]], host: str, port: int, dev: bool) -> list[str]:
    return [*tools["pnpm"], "dev" if dev else "start", "-p", str(port), "-H", host]


# -- processes ---------------------------------------------------------------


def run_step(label: str, cmd: list[str], cwd: Path, env: Mapping[str, str]) -> None:
    log(label)
    started = time.monotonic()
    proc = subprocess.run(cmd, cwd=cwd, env=dict(env))
    if proc.returncode != 0:
        raise DemoError(f"{label} failed (exit {proc.returncode})")
    log(f"{label} ok ({time.monotonic() - started:.0f}s)")


def spawn(cmd: list[str], cwd: Path, env: Mapping[str, str]) -> subprocess.Popen:
    kwargs: dict = {"cwd": cwd, "env": dict(env)}
    if WINDOWS:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(cmd, **kwargs)


def stop(proc: subprocess.Popen) -> None:
    """Stop a process and everything it started (pnpm -> node -> next)."""
    if proc.poll() is not None:
        return
    if WINDOWS:
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def account_hint(mock: bool) -> str:
    if mock:
        return "log in as admin@offbeat.test with the password mock-password"
    make = "uv run --directory api python -m offbeat_api.admin create-admin --email you@example.com"
    return f"making clips needs an account. No account yet? {make}"


def wait_http(url: str, procs: list[subprocess.Popen], timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for p in procs:
            if p.poll() is not None:
                raise DemoError(f"a server exited (code {p.returncode}) before {url} answered")
        try:
            with urllib.request.urlopen(url, timeout=3) as res:
                if res.status < 500:
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.5)
    raise DemoError(f"{url} did not answer within {timeout:.0f}s")


# -- main --------------------------------------------------------------------


def parse_args(argv: list[str] | None = None):
    p = argparse.ArgumentParser(prog="offbeat_api.demo", description=__doc__.split("\n")[0])
    p.add_argument("--mock", action="store_true", help="serve sample clips, no audio/render")
    p.add_argument("--dev", action="store_true", help="next dev instead of build + start")
    p.add_argument("--skip-setup", action="store_true", help="skip installs and the web build")
    p.add_argument("--check", action="store_true", help="start, check both answer, then stop")
    p.add_argument("--api-port", type=int, default=8000)
    p.add_argument("--web-port", type=int, default=3000)
    p.add_argument(
        "--public-host",
        default="",
        help="IP or name other devices use to reach this machine (binds 0.0.0.0)",
    )
    p.add_argument("--timeout", type=float, default=120.0, help="seconds to wait for each server")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    env_file = REPO_ROOT / ".env"
    dotenv = parse_env_file(env_file.read_text(encoding="utf-8")) if env_file.is_file() else {}
    env = build_env(os.environ, dotenv, args)
    host = "0.0.0.0" if args.public_host else "127.0.0.1"
    procs: list[subprocess.Popen] = []
    try:
        tools = check_tools(env, args.mock)
        for port in (args.api_port, args.web_port):
            if not port_free(port):
                raise DemoError(f"port {port} is busy: stop what uses it or pick another port")
        if not args.mock and not env.get("GEMINI_API_KEY"):
            log("GEMINI_API_KEY not set: captions and calendar use the built-in fallback")
        if not args.skip_setup:
            for label, cmd, cwd in setup_steps(tools, env, args.dev):
                run_step(label, cmd, cwd, env)
        Path(env["STORAGE_DIR"]).mkdir(parents=True, exist_ok=True)

        log(f"starting api on :{args.api_port} ({'mock' if args.mock else 'real'} pipeline)")
        procs.append(spawn(api_cmd(tools, host, args.api_port), REPO_ROOT / "api", env))
        log(f"starting web on :{args.web_port}")
        procs.append(spawn(web_cmd(tools, host, args.web_port, args.dev), REPO_ROOT / "web", env))
        wait_http(f"http://127.0.0.1:{args.api_port}/health", procs, args.timeout)
        wait_http(f"http://127.0.0.1:{args.web_port}/", procs, args.timeout)

        shown = args.public_host or "localhost"
        log(f"ready: open http://{shown}:{args.web_port}  (api {env['NEXT_PUBLIC_API_URL']})")
        log(account_hint(args.mock))
        if args.check:
            log("check passed, stopping")
            return 0
        log("Ctrl+C stops everything")
        while all(p.poll() is None for p in procs):
            time.sleep(1)
        dead = next(p for p in procs if p.poll() is not None)
        raise DemoError(f"a server exited with code {dead.returncode}")
    except DemoError as e:
        log(f"error: {e}")
        return 1
    except KeyboardInterrupt:
        log("stopping")
        return 0
    finally:
        for p in procs:
            stop(p)


if __name__ == "__main__":
    sys.exit(main())
