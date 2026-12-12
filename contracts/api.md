# API Contract

Base URL (local): `http://localhost:8000`

## 1. Create Job
`POST /jobs`
- **Content-Type:** `multipart/form-data`
- **Fields:**
  - `audio`: audio file (`.mp3` / `.wav`)
  - `media`: 1+ artist photos or video clips (`.jpg`, `.png`, `.mp4`, `.mov`)
  - `poster` (optional): one image every clip ends on, such as the release artwork or a tour poster (`.jpg`, `.png`, `.webp`). It is never used as a normal shot.
  - `artist_name` (optional): string
  - `track_title` (optional): string
- **Response (`202 Accepted`):** Matches `contracts/job_status.schema.json` (initial state `queued`).
- **Errors:** `422` when the audio or media is missing, a file has another type, or the poster cannot be opened as an image.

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
