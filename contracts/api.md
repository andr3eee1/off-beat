# API Contract

Base URL (local): `http://localhost:8000`

**Login:** making a clip job or a brand match needs a session, and only its owner or an admin can open it (sections 1 and 5). `GET /health` and `/auth/*` are open.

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
- **Needs a session**, like `POST /brand/matches`. The job belongs to that account. These are checked before the files are read, so a refused upload is never stored:

| Error | When |
|---|---|
| `401 no_session` | not logged in, or the session ended |
| `403 account_disabled` | |
| `403 bad_origin` | sent from another site |
| `429 too_many_jobs` | the user already has 2 jobs queued or running, clip jobs and brand matches together. Admins have no limit |
| `503 not_ready` | the accounts database is down |

- These and the `404 not_found` of sections 2 to 7 are `{"error": "...", "code": "..."}`, like in "Accounts". The other errors are `{"detail": ...}`.
- **Errors:** `422` when the audio or media is missing, a file has another type, the poster cannot be opened as an image, or `subtitles` is neither `true` nor `false`.

## 2. Get Job Status & Results
`GET /jobs/{id}`
- **Response (`200 OK`):** Matches `contracts/job_status.schema.json`.
- Includes pipeline stage (`queued` | `analyzing` | `rendering` | `generating_copy` | `done` | `failed`), progress percentage, list of generated clips, captions, hashtags, and 2-week posting calendar.
- **Only for its owner and admins**, like everything in sections 2 to 4, 6 and 7. Anyone else gets `404 not_found`, the same answer as for an unknown id. Jobs and matches made before accounts were needed have no owner, and stay open to whoever has the id.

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
- **Errors:** those of `POST /jobs` about the session and the limit. `422` when the brief is missing, empty or too long, the length is not one of the three, or the ad video has another type, is empty or is over 200 MB.

## 6. Get a Match
`GET /brand/matches/{match_id}`
- **Response (`200 OK`):** Matches `contracts/brand_match.schema.json`.
- `status` goes `queued` -> `parsing_brief` -> `ranking` -> `cutting` -> `syncing` (only with an ad video) -> `quoting` -> `done`, or ends in `failed` with a message in `error`. Poll until `done` or `failed`.
- `results` is empty until `done`. `done` with no results means no track fits.
- Tracks with a `block` flag are the "filtered out" ones: they come last and have no cuts, quote or licence.
- **Errors:** `404 not_found` for an unknown match or one of another account.

## 7. Play a Match's Cuts and Synced Ad
Use the URLs from the result (`cuts`, `synced_video_url`), do not build them by hand.
- `GET /brand/matches/{match_id}/tracks/{track_id}/cuts/{length}`: audio, the type is in `Content-Type`
- `GET /brand/matches/{match_id}/tracks/{track_id}/video`: `video/mp4`
- Both support HTTP Range requests. **Errors:** `404` when there is no such file.

With `OFFBEAT_PIPELINE=mock` every match ends on the result in `contracts/mocks/brand_match.mock.json` and the cuts are a tone. There, the match `match_mock_001` always exists and is done. It belongs to `user@offbeat.test`.

# Accounts

People make clips and matches with an account and find them there again. An `admin` also has the dashboard.

- Answers match the `$defs` in `contracts/account.schema.json` (sections 8 and 9) and `contracts/admin.schema.json` (section 10), named in **bold** below. Each has an example in `contracts/mocks/account_*.mock.json` or `admin_*.mock.json`.
- Bodies are JSON. Times are ISO 8601 in UTC.
- Errors are `{"error": "...", "code": "..."}` (**error**). `error` can be shown to the user, `code` is for the app.
- The web app calls these on its own origin (nginx `/backend` in production, a Next.js rewrite in dev), with the session cookie.
- A `POST`, `PATCH` or `DELETE` whose `Origin` is another site gets `403 bad_origin`. The proxy must pass the site's host in `Host` or `X-Forwarded-Host`.
- `limit` is 1 to 200, 50 by default. Send `next_cursor` back as `cursor` for the next page; it is null on the last one. Anything else gets `422 invalid_input`.
- While the accounts database is down they all answer `503 not_ready`, and so does everything above that has an owner.

**Session cookie** `offbeat_session`: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` behind https. It lasts 7 days from the last use.

**Settings** (`.env`):
- `DATABASE_URL`, for example `postgresql+psycopg://offbeat:<password>@127.0.0.1:5432/offbeat`. Without it, SQLite in `STORAGE_DIR/offbeat.db`.
- `ADMIN_INVITE_CODE`: whoever registers with it is an admin. It stops working once there is an admin.

## 8. Register and Log In
One register and one login for everyone.

| Request | Answer | Errors |
|---|---|---|
| `POST /auth/register` `{email, password, name, invite_code?}` | `201` **user_answer** + cookie | `403 invalid_invite`, `409 email_taken`, `422 invalid_input`, `429 too_many_tries` |
| `POST /auth/login` `{email, password}` | `200` **user_answer** + cookie | `401 wrong_login`, `403 account_disabled`, `429 too_many_tries` |
| `POST /auth/logout` | `204`, also without a session | |
| `GET /auth/me` | `200` **user_answer** | `401 no_session`, `403 account_disabled` |

- Anyone can register and gets the role `user`. A password has 10 to 200 characters, a name 1 to 100. Emails ignore upper and lower case.
- With an `invite_code` from an admin, or with `ADMIN_INVITE_CODE` while there is no admin, the account is an `admin`. Leave the field out, or send it empty or null, without one.
- A code that does not work gives `invalid_invite` and no account, never a plain `user`. Unknown, used, expired and revoked codes, and one made for another email, all give the same answer. An invite works once.
- `wrong_login` does not say whether the email exists. `account_disabled` only comes after the right password. Disabling a user also ends their sessions, so they log in again if they are enabled later.
- 5 failed logins for an email from one address in 15 minutes give `429`, and so does a 6th registration from one address in an hour. `Retry-After` has the seconds to wait.

## 9. My Account
For any logged-in user. Without a session, `401 no_session`.

| Request | Answer | Errors |
|---|---|---|
| `GET /account` | **user_answer** | |
| `PATCH /account` `{name}` | **user_answer** | `422 invalid_input` |
| `POST /account/password` `{current_password, new_password}` | `204`, and every other session of the user ends | `403 wrong_password`, `422 invalid_input`, `429 too_many_tries` after 5 wrong ones in 15 minutes |
| `GET /account/jobs?limit=&cursor=` | **account_jobs** | |
| `GET /account/matches?limit=&cursor=` | **account_matches** | |

**What is mine:** every job and match is saved to the account that sent it, so a page sends and reads them through `/backend`, with the session cookie.

## 10. Admin Dashboard
Every `/admin/*` request needs a session of an `admin`: `401 no_session` without one, `403 not_admin` for a `user`, `403 account_disabled` for a disabled one. An unknown id gives `404 not_found`.

| Request | Answer | Errors |
|---|---|---|
| `GET /admin/queue` | **queue** | |
| `GET /admin/queue/stream` | Server-Sent Events, see below | |
| `GET /admin/jobs?status=&q=&limit=&cursor=` | **jobs_page** | `422 invalid_input` |
| `GET /admin/jobs/{id}` | **job_detail** | |
| `GET /admin/jobs/{id}/output` | **job_output** | |
| `GET /admin/jobs/{id}/output/{name}?tail=` | the file, see below | `422 invalid_input` |
| `POST /admin/jobs/{id}/cancel` | **job** | `409 wrong_state` when it already ended |
| `POST /admin/jobs/{id}/retry` | **job**, queued again with `attempt` one higher | `409 wrong_state` when it has not failed |
| `DELETE /admin/jobs/{id}` | `204`, its files are deleted too | `409 wrong_state` while it is running: cancel it first |
| `GET /admin/stats` | **stats** | |
| `GET /admin/users?role=` | **users**, all or only one role | `422 invalid_input` |
| `PATCH /admin/users/{id}` `{disabled?, role?}` | **user_answer** | `409 own_account` for yourself, `409 last_admin` if nobody could use the dashboard after it, `422 invalid_input` with neither field |
| `GET /admin/invites` | **invites** | |
| `POST /admin/invites` `{email?}` | `201` **invite** that makes an admin, valid for 7 days | `422 invalid_input` |
| `DELETE /admin/invites/{code}` | `204` | |
| `GET /admin/audit?limit=&cursor=` | **audit_page** | `422 invalid_input` |

- `status` is one job status, or `running` for every job between `queued` and the end. `q` searches the artist, the track and the id.
- A new `role` counts from the next request. A user who is an `admin` no more loses the dashboard at once, and keeps the account.
- `owner` of a job is the account it was sent from, or null for one from before accounts were needed.
- A queued job is cancelled at once, a running one when its current stage ends. It becomes `failed` with "Cancelled by an admin." in `error`.
- `max_jobs` is for clip jobs. Brand matches run next to them, one at a time, so `running` can have one more.
- A job that a restart interrupted is listed as `queued`, but it is not in the queue until someone opens it or it is cancelled and retried.

**Job output:** what a job made and was given, to find out what went wrong.
- `log`: `api.log` (what the API did for the job: stages with their times, warnings, errors with the traceback), `audio.log`, `render.log`, and `tracks/<track>/*.log` of a brand match. Jobs from before this have no `api.log`.
- `output`: what the stages answered (`audio.out`, `render.out`), `analysis.json` and `media_tags.json`.
- `record`: `job.json` or `match.json`, the job as it is saved.
- `media`: the uploads (`input/*`, the `ad.*` of a brand match) and the 9:16 crops of each band member (`framed/views/*.mp4`).
- A job that was tried again has the files of the later attempts in `attempt_2/...` and so on.
- Put a `name` from the list in the address as it is, with its slashes. Any other name gives `404 not_found`.
- `media` comes with its own type and supports `Range`, so a `<video>` can play and seek it. The rest is `text/plain`: all of it, or the last `tail` lines. At most 5 MB are sent, the end of the file, after a first line that starts with `[truncated`.
- Keys, passwords and session cookies are replaced with `[hidden]`.

**Stream:** first one `job` event for every job in the queue, then one whenever a job's status or progress changes, also when it ends. A `ping` comes every 15 seconds. A deleted job sends nothing.
```
event: job
data: {"id": "job_mock_101", "kind": "clips", "status": "rendering", "progress": 58, ...}

event: ping
data: {}
```

## 11. Accounts Mock
With `OFFBEAT_PIPELINE=mock` the API answers sections 8 to 10 from memory, starting from the files in `contracts/mocks/` every time it starts.
- `admin@offbeat.test` is an admin and `user@offbeat.test` is a user with a few jobs and a match. The password of both is `mock-password`. These only exist in the mock.
- Making and opening jobs and matches needs a login there too. Only what is sent to it counts for the limit of 2, not the made-up jobs. The sample clips belong to nobody.
- `MOCK-INVITE` is a free admin invite, and `MOCK-INVITE-KAI` only works for `kai@offbeat.test`.
- Jobs and matches sent while logged in show up in `/account/jobs` and `/account/matches`, but not in the dashboard.
- `output` of a made-up job has short logs and a sound. With sample clips (`MOCK_CLIPS_DIR`) there is a video too.
- The queue always moves: three made-up jobs run one after the other, about 13 seconds each, and start over. Cancel, retry and delete work on them; a cancelled one stays out until you retry it.
