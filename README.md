# Off Beat

AI that understands a song (beats, hook, drops, lyrics, mood) and turns it into ready-to-post content for artists: beat-synced 9:16 clips for TikTok and Instagram Reels, with captions, hashtags and a posting calendar.

Built at HACKSTAGE 2026 (Bucharest, 12-13 December) by team Off Beat.

## Repository layout

| Folder | What it holds |
|---|---|
| `audio/` | Track analysis: beats, downbeats, sections, hook, drops, lyrics, energy |
| `render/` | Clip generation: 9:16 MP4s cut on the beat from templates |
| `api/` | FastAPI server that runs the pipeline and writes the AI copy |
| `web/` | Next.js app: upload, progress, clip grid, export |
| `contracts/` | Shared data formats, API spec and mock data |

See `CLAUDE.md` for the team's working rules.

## Copyright

Copyright (c) 2026 Off Beat. All rights reserved.
No license is granted to use, copy, modify or distribute this code.
