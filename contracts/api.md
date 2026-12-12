# API Contract

Base URL (local): `http://localhost:8000`

## 1. Create Job
`POST /jobs`
- **Content-Type:** `multipart/form-data`
- **Fields:**
  - `audio`: audio file (`.mp3` / `.wav`)
  - `media`: 1+ artist photos or video clips (`.jpg`, `.png`, `.mp4`, `.mov`)
  - `artist_name` (optional): string
  - `track_title` (optional): string
- **Response (`202 Accepted`):** Matches `contracts/job_status.schema.json` (initial state `queued`).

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
