# API Contract

Base URL (local): `http://localhost:8000`

## 1. Create Job
`POST /jobs`
- **Content-Type:** `multipart/form-data`
- **Fields:**
  - `audio`: audio file (`.mp3` / `.wav`)
  - `media`: 1+ artist photos or video clips (`.jpg`, `.png`, `.mp4`, `.mov`)
  - `poster` (optional): one image every clip ends on, such as the release artwork or a tour poster (`.jpg`, `.png`, `.webp`). It is never used as a normal shot.
  - `subtitles` (optional): `true` (default) or `false`. With `false` the lyrics are not looked for, so no clip has lyric text and the job is faster.
  - `artist_name` (optional): string
  - `track_title` (optional): string
- **Response (`202 Accepted`):** Matches `contracts/job_status.schema.json` (initial state `queued`).
- **Errors:** `422` when the audio or media is missing, a file has another type, the poster cannot be opened as an image, or `subtitles` is neither `true` nor `false`.

## 2. Get Job Status & Results
`GET /jobs/{id}`
- **Response (`200 OK`):** Matches `contracts/job_status.schema.json`.
- Includes pipeline stage (`queued` | `analyzing` | `rendering` | `generating_copy` | `done` | `failed`), progress percentage, list of generated clips, captions, hashtags, and 2-week posting calendar.

## 3. Stream / Download Single Clip
`GET /clips/{id}`
- **Response (`200 OK`):** `video/mp4` (supports HTTP Range requests for simultaneous grid playback).

## 4. Export Pack
`GET /jobs/{id}/export`
- **Response (`200 OK`):** `application/zip` containing all rendered MP4 clips + `copy_and_calendar.json`.

## 5. Match Tracks to a Brand Brief (SyncScout)
`POST /brand/matches`
- **Content-Type:** `multipart/form-data`
- **Fields:**
  - `brief`: string, 1-2000 characters
  - `length`: `30` | `15` | `6` (seconds)
  - `ad_video` (optional): the brand's ad (`.mp4`, `.mov`)
- **Response (`202 Accepted`):** `{"match_id": "..."}`
- **Errors:** `422` when the brief is missing, empty or too long, the length is not one of the three, or the ad video has another type, is empty or is over 200 MB.

## 6. Get a Match
`GET /brand/matches/{match_id}`
- **Response (`200 OK`):** Matches `contracts/brand_match.schema.json`.
- `status` goes `queued` -> `parsing_brief` -> `ranking` -> `cutting` -> `syncing` (only with an ad video) -> `quoting` -> `done`, or ends in `failed` with a message in `error`. Poll until `done` or `failed`.
- `results` is empty until `done`. `done` with no results means no track fits.
- Tracks with a `block` flag are the "filtered out" ones: they come last and have no cuts, quote or licence.
- **Errors:** `404` unknown match.

## 7. Play a Match's Cuts and Synced Ad
Use the URLs from the result (`cuts`, `synced_video_url`), do not build them by hand.
- `GET /brand/matches/{match_id}/tracks/{track_id}/cuts/{length}`: audio, the type is in `Content-Type`
- `GET /brand/matches/{match_id}/tracks/{track_id}/video`: `video/mp4`
- Both support HTTP Range requests. **Errors:** `404` when there is no such file.

With `OFFBEAT_PIPELINE=mock` every match ends on the result in `contracts/mocks/brand_match.mock.json` and the cuts are a tone. There, the match `match_mock_001` always exists and is done.

# Admin

For the admin area only. Everything above stays open, without login.

- Answers match the `$defs` in `contracts/admin.schema.json`, named in **bold** below. Each has an example in `contracts/mocks/admin_*.mock.json`.
- Bodies are JSON. Times are ISO 8601 in UTC.
- Errors are `{"error": "...", "code": "..."}` (**error**). `error` can be shown to the user, `code` is for the app. The endpoints above keep answering `{"detail": ...}`.
- The web app calls these on its own origin (nginx `/backend` in production, a Next.js rewrite in dev), with the session cookie.
- A `POST`, `PATCH` or `DELETE` whose `Origin` is another site gets `403 bad_origin`. The proxy must pass the site's host in `Host` or `X-Forwarded-Host`.

**Session cookie** `offbeat_session`: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` behind https. It lasts 7 days from the last use.

**Settings** (`.env`):
- `DATABASE_URL`, for example `postgresql+psycopg://offbeat:<password>@127.0.0.1:5432/offbeat`. Without it, SQLite in `STORAGE_DIR/offbeat.db`.
- `ADMIN_INVITE_CODE`: lets the first admin register. It stops working once there is an admin.

## 8. Login
| Request | Answer | Errors |
|---|---|---|
| `POST /auth/register` `{email, password, name, invite_code}` | `201` **user_answer** + cookie | `403 invalid_invite`, `409 email_taken`, `422 invalid_input` |
| `POST /auth/login` `{email, password}` | `200` **user_answer** + cookie | `401 wrong_login`, `403 account_disabled`, `429 too_many_tries` |
| `POST /auth/logout` | `204`, also without a session | |
| `GET /auth/me` | `200` **user_answer** | `401 no_session`, `403 account_disabled` |

- A password has 10 to 200 characters, a name 1 to 100. Emails ignore upper and lower case.
- An invite works once. An unknown, used, expired or revoked code, or one made for another email, all give the same `invalid_invite`.
- `wrong_login` does not say whether the email exists. `account_disabled` only comes after the right password. Disabling a user also ends their sessions, so they log in again if they are enabled later.
- 5 failed logins for an email from one address in 15 minutes give `429`, with the seconds to wait in `Retry-After`.

## 9. Admin Dashboard
Every `/admin/*` request without a session gets `401 no_session`, and a disabled user gets `403 account_disabled`. An unknown id gives `404 not_found`.

| Request | Answer | Errors |
|---|---|---|
| `GET /admin/queue` | **queue** | |
| `GET /admin/queue/stream` | Server-Sent Events, see below | |
| `GET /admin/jobs?status=&q=&limit=&cursor=` | **jobs_page** | `422 invalid_input` |
| `GET /admin/jobs/{id}` | **job_detail** | |
| `POST /admin/jobs/{id}/cancel` | **job** | `409 wrong_state` when it already ended |
| `POST /admin/jobs/{id}/retry` | **job**, queued again with `attempt` one higher | `409 wrong_state` when it has not failed |
| `DELETE /admin/jobs/{id}` | `204`, its files are deleted too | `409 wrong_state` while it is running: cancel it first |
| `GET /admin/stats` | **stats** | |
| `GET /admin/users` | **users** | |
| `PATCH /admin/users/{id}` `{disabled}` | **user_answer** | `409 own_account` for yourself |
| `GET /admin/invites` | **invites** | |
| `POST /admin/invites` `{email?}` | `201` **invite**, valid for 7 days | `422 invalid_input` |
| `DELETE /admin/invites/{code}` | `204` | |
| `GET /admin/audit?limit=&cursor=` | **audit_page** | `422 invalid_input` |

- `status` is one job status, or `running` for every job between `queued` and the end. `q` searches the artist, the track and the id.
- `limit` is 1 to 200, 50 by default. Send `next_cursor` back as `cursor` for the next page; it is null on the last one.
- A queued job is cancelled at once, a running one when its current stage ends. It becomes `failed` with "Cancelled by an admin." in `error`.
- `max_jobs` is for clip jobs. Brand matches run next to them, one at a time, so `running` can have one more.
- A job that a restart interrupted is listed as `queued`, but it is not in the queue until someone opens it or it is cancelled and retried.

**Stream:** first one `job` event for every job in the queue, then one whenever a job's status or progress changes, also when it ends. A `ping` comes every 15 seconds. A deleted job sends nothing.
```
event: job
data: {"id": "job_mock_101", "kind": "clips", "status": "rendering", "progress": 58, ...}

event: ping
data: {}
```

## 10. Admin Mock
With `OFFBEAT_PIPELINE=mock` the API answers all of this from memory, starting from the files in `contracts/mocks/` every time it starts. Outside mock mode it works on the real jobs, and answers `503 not_ready` while the accounts database is down; the public endpoints keep working.
- Log in with `admin@offbeat.test` / `mock-password`. These only exist in the mock.
- `MOCK-INVITE` is a free invite, and `MOCK-INVITE-KAI` only works for `kai@offbeat.test`.
- The queue always moves: three made-up jobs run one after the other, about 13 seconds each, and start over. Cancel, retry and delete work on them; a cancelled one stays out until you retry it. Jobs sent from the studio do not show up.
