# Running the demo

One command, from the repo root:

```
uv run --directory api python -m offbeat_api.demo
```

It loads `.env` from the repo root, installs every area (`uv sync` in audio,
render and api, `pnpm install` + `pnpm build` in web), starts the API on :8000
and the web app on :3000, waits until both answer and prints the URL to open.
Ctrl+C stops both.

Needs: uv, node 20+, ffmpeg. pnpm is used if installed, otherwise corepack or npx.
`GEMINI_API_KEY` in `.env` turns on the AI captions and calendar; without it
the built-in fallback copy is used.

## Flags

| Flag | What it does |
|---|---|
| `--check` | Start everything, check both answer, stop. Run it before going on stage. |
| `--skip-setup` | No installs or web build (second start onwards, or offline). |
| `--mock` | Fallback: the API serves sample clips from `api/mock-clips` (or `MOCK_CLIPS_DIR`) instead of running audio and render. No ffmpeg needed. |
| `--dev` | `next dev` instead of build + start. |
| `--public-host <ip>` | Bind on all interfaces so another device (projector laptop, phone) can open `http://<ip>:3000`. |
| `--api-port`, `--web-port` | Other ports if 8000/3000 are taken. |

Other settings come from the environment or `.env`: `STORAGE_DIR`,
`OFFBEAT_LYRICS=0` (skip Whisper, faster), `OFFBEAT_FACES=0` (plain centre crop),
`OFFBEAT_MAX_JOBS`, `OFFBEAT_LLM=0`.

Jobs are saved in `STORAGE_DIR`. After a restart, an open results page keeps working and
an interrupted job continues by itself. This does not apply to `--mock`.

## Before the demo

1. On the demo machine: `git pull`, then run with `--check` twice.
2. `uv run --directory api python -m offbeat_api.faces` downloads the face recognition
   model (37 MB). Without it the largest face in a group photo is taken as the artist.
3. `uv run --directory api python -m offbeat_api.copywriting` tries the Gemini key in a few
   seconds and prints sample captions.
4. Run one real job with the demo track, so Whisper and the Python caches are warm.
5. On the fallback machine: same steps, plus `--mock --check` with sample clips in place.
6. If the live run fails on stage: restart with `--skip-setup --mock`, or play the backup video.
