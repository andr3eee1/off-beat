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
`OFFBEAT_MAX_JOBS`, `OFFBEAT_LLM=0`, `OFFBEAT_FRAMING_WAIT`.

`OFFBEAT_FRAMING_WAIT` is how many seconds a job with videos waits for the close-ups of the band
members once the audio is analysed (30 by default). On a slow server that can be too short: the
clips then have no close-ups, and the job's `api.log` says "member close-ups skipped". Set it to
300 there.

Making clips and brand matches needs an account. Make one before the demo, an admin has no
limit on how many jobs run (a user has 2 at a time):

```
uv run --directory api python -m offbeat_api.admin create-admin --email you@example.com
```

With `--mock`, log in as `admin@offbeat.test` with the password `mock-password`.

Jobs are saved in `STORAGE_DIR`. After a restart, an open results page keeps working and
an interrupted job continues by itself. This does not apply to `--mock`.

## Before the demo

1. On the demo machine: `git pull`, then run with `--check` twice.
2. `uv run --directory api python -m offbeat_api.faces` downloads the face recognition
   model (37 MB). Without it the largest face in a group photo is taken as the artist.
3. `uv run --directory api python -m offbeat_api.copywriting` tries the Gemini key in a few
   seconds and prints sample captions.
4. Log in and run one real job with the demo track, so Whisper and the Python caches are warm.
5. On the fallback machine: same steps, plus `--mock --check` with sample clips in place.
6. If the live run fails on stage: restart with `--skip-setup --mock`, or play the backup video.

## Admin area

`/admin` in the web app shows the live queue, every job and its logs, and the users. The public
landing page works without login.

- Anyone can register, as a plain user. Whoever registers with `ADMIN_INVITE_CODE` from `.env`
  is an admin; the code stops working once there is one. Admins make more admins from the
  dashboard, with an invite or by changing a user's role.
- Accounts are in the database from `DATABASE_URL` (PostgreSQL, `deploy/install-db.sh` sets it
  up). Without it they are in SQLite, in `STORAGE_DIR/offbeat.db`. Tables are made at start.
- Clips and matches belong to the account that made them. Only it and the admins can open them.
  The ones from before accounts were needed stay open to whoever has the link.
- From the command line, on the server (the first two ask for the password):
  ```
  uv run --directory api python -m offbeat_api.admin create-admin --email you@example.com
  uv run --directory api python -m offbeat_api.admin reset-password --email you@example.com
  uv run --directory api python -m offbeat_api.admin set-role --email you@example.com --role admin
  ```
- If the database is down nobody can log in, and no clips can be made.
- Tests on PostgreSQL: set `OFFBEAT_TEST_DATABASE_URL` to an empty test database. Its tables are dropped.

## SyncScout catalogue

The songs offered to brands are in one folder, `storage/catalogue` by default (gitignored):

1. Copy `api/catalogue.example.json` there as `catalogue.json` and replace the invented songs
   with yours. Every field is explained at the top of `api/offbeat_api/catalogue.py`.
2. Put the audio files next to it, with the names from `file`. Only songs we may use.
3. `uv run --directory api --extra vibe python -m offbeat_api.catalogue index` checks the file
   and listens to the songs: vibe, beats and lyrics. The first run downloads torch and the
   model (about 600 MB for the model) and takes up to a few minutes per song. Run it again
   after any change; unchanged songs are skipped.
4. `uv run --directory api --extra vibe python -m offbeat_api.matching "<brief>"` shows the
   ranking for a brief.

With the catalogue in place, the Brand match tab works on real songs. `python -m offbeat_api.demo`
installs what it needs, and the API loads the vibe model when it starts: send one brief before
going on stage. Matches are saved in `STORAGE_DIR/matches` and survive a restart, like jobs.
