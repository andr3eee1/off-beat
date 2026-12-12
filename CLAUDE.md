# Off Beat - HACKSTAGE

AI application that analyzes music (beats, downbeats, hook/chorus, drops, timestamped lyrics, mood) and turns it into content:
1. **Auto-Clips for Artists (Core / Live Demo):** 10+ beat-synced 9:16 clips + AI captions, hashtags, and a 2-week posting calendar.
2. **Brand Track Matching (Bonus / After 18:00):** Match catalog tracks to a brand brief, 30/15/6s cuts, lyrics/rights check, license offer.

## Repository Structure & Ownership
The repo is structured by application component. Each agent owns its directory. **Do not modify another component's directory without coordinating in team chat first.**

- `audio/` - **Role 1 (Audio):** Track analysis (`librosa` + Whisper). Input: audio file. Output: `contracts/audio_analysis.schema.json`.
- `render/` - **Role 2 (Render):** Video generation (`ffmpeg` / Python). Input: audio analysis JSON + artist photos/clips. Output: 10+ MP4 clips (9:16, 1080x1920, 7-20s, cuts strictly on downbeats, 5 templates: POV lyrics, beat photo dump, drop transition, karaoke, behind the scenes). Target: 10 clips rendered in <60s.
- `web/` - **Role 3 (Web):** Next.js frontend. Upload track + media, live job progress, 10-clip simultaneous grid, AI copy/calendar view, `.zip` export.
- `api/` - **Role 4 (API + AI):** FastAPI orchestrator (`upload -> audio -> render -> LLM copy/hashtags/calendar`), demo deployment, and post-18:00 brand matching bonus.
- `contracts/` - Shared data schemas, API spec, and mock JSON fixtures.
- `deploy/` - Server setup scripts (database install). Shared; changes go through an issue and a PR like everything else.

## Tech Stack & Tooling
- **Python:** Python 3.11+, `uv` for dependency management, `ruff` for linting/formatting.
- **Web:** Node 20+, `pnpm`, Next.js.
- **Secrets:** Never commit keys. Use `.env` locally (gitignored) and GitHub Secrets in CI/deploy.
- **License:** None (All rights reserved).

## Workflow Rules
1. **Work against mocks first:** Until upstream/downstream components are ready, develop and test against `contracts/mocks/`.
2. **Contracts are law:** Any schema or endpoint change must be updated in `contracts/` and announced to the team first.
3. **Git discipline:** One feature branch per task, small PRs into `main`, merge frequently.
4. **No plan docs in repo:** Role prompts and hackathon schedules stay outside git.
5. **No AI attribution:** commits, PRs, issues and code comments never mention AI tools. No `Co-Authored-By` trailers, no "Generated with ..." lines, no session links. Write every message as the human author would.

## Owners
GitHub usernames, so agents know whom to @mention.

| Area | Folder | Owner |
|---|---|---|
| Audio | `audio/` | `@andr3eee1` |
| Render | `render/` | `@Tibi201` |
| Web | `web/` | `@spdvla` |
| API + AI | `api/` | `@GreenBud4623` |

## GitHub Issues and the Project board
All work is tracked as GitHub Issues on the project board **"Off Beat - HACKSTAGE"**. The board is the single source of truth for who is doing what.

Board column: **Status** (Todo, In progress, Blocked, In review, Done).

Labels carry everything else: area (`area:audio`, `area:render`, `area:web`, `area:api`), priority (`P0` = needed for the live demo, `P1` = nice to have, `P2` = bonus after 18:00), size (`size:S` ~1h, `size:M` ~3h, `size:L` ~6h), plus `contract`, `gemini-review` and `blocked`.

To change an issue's Status from the terminal, see "Moving cards on the board" below.

### Every time you start work
0. `gh pr list --author @me --state open` - finish your own open PRs first: rebase on `main` if needed, and merge each one only when CI is green **and** its `Review` comment is posted (Finishing step 4). If the review is missing, do it now: re-read the diff, tick "Done when", test on real input, post the comment, then merge. Only then pick new work.
1. `gh issue list --label contract --state open` - read every open contract change first.
2. `gh issue list --state open --search "no:assignee"` - an open issue must never be left unassigned. Assign any that are in your area to yourself (`gh issue edit <n> --add-assignee @me`). For one in another area, assign that area's owner from the Owners table and @mention them in a comment.
3. `gh issue list --assignee @me --state open` - pick the highest-priority issue (P0 before P1 before P2) that is not blocked.
4. Move it to **In progress** on the board and comment `Started`.
5. `git checkout main && git pull`, then create a branch named `<issue-number>-<short-name>`, e.g. `12-hook-detection`.

### While working
- Stay inside your area's folder. If you need a change elsewhere, comment on that area's issue and @mention its owner; do not edit their folder.
- If you are blocked by another area (and mocks cannot unblock you): add the `blocked` label, set Status to **Blocked**, comment what you are waiting for (link the issue), then pick another task.
- Need a new task? Open an issue with the Task template, the right `area:` and priority labels and an assignee, and add it to the board.
- **Every issue has an assignee from the moment it is opened.** Always pass `--assignee` to `gh issue create`: `@me` for your own area, or the area's owner from the Owners table (for example `--assignee andr3eee1` for audio). Issues for everyone (like the demo) are assigned to all four owners. An issue nobody is assigned to does not show up in anyone's `--assignee @me` list, so it gets lost.

### Breaking work down
The starting issues are the big milestones for each area. Break them down yourself as you go:
- **Small steps (under ~1h):** keep them as a checklist in the issue body (`- [ ] step`) and tick them off as you finish. Edit with `gh issue edit <n> --body-file <file>`.
- **Real sub-tasks (~1h or more, or work someone else might pick up):** create a sub-issue under the milestone, with the same `area:` label and a priority label:
  ```
  NEW=$(gh issue create --title "<Area>: <task>" --body "<goal + done when>" --label "area:<area>,P0,size:S" --assignee @me | grep -o '[0-9]*$')
  ID=$(gh api repos/andr3eee1/off-beat/issues/$NEW -q .id)
  gh api repos/andr3eee1/off-beat/issues/<parent>/sub_issues -F sub_issue_id=$ID
  ```
- **Bugs and follow-ups** you find in your own area: open them right away as issues instead of keeping them in your head, so the board stays the truth.
- Requests and questions for another area go as a comment on that area's issue, with an @mention of the owner. The exception is a concrete bug you found in another area while testing: open it as an issue with that area's `area:` label, a priority label and `--assignee <owner>`, and @mention the owner in the body.

### Finishing
1. Sync with the others first: `git fetch origin && git rebase origin/main`, fix any conflicts in your own folder, and rerun lint and tests. Then open a small PR into `main` using the PR template; its description starts with `Closes #<issue>`.
2. Say in the PR what is now ready for other areas and how to call it.
3. Move the issue to **In review**. It moves to **Done** when the PR is merged.
4. **In review = your own second look, then a real test.** While CI runs, review your PR as if someone else wrote it:
   - **Re-read the whole diff** (`gh pr diff <pr>`): look for bugs, leftover debug code, missed edge cases (empty input, very short or long tracks, missing files), changes outside your folder, and anything that could break the main auto-clips flow. Fix what you find in the same PR.
   - **Check it against the issue's "Done when"**: tick each box that is really done (`gh issue edit <n> --body-file <file>`). If a box is not done, either finish it or say in the PR why and open a follow-up issue.
   - **Test it for real, not only the unit tests:** run the CLI, endpoint or page on real input (a real track, real photos or videos, the mock for anything upstream that isn't ready) and look at the result: listen to the audio, watch the clip, open the page. If the change touches the clip pipeline, run one full job and check it still produces 10 clips.
   - **Post a `Review` comment on the PR** with what you checked, the commands you ran, and the results (timings, file sizes, what you saw or heard). Fixes go in new commits before merging.
5. CI must pass before merging. Merge often; do not sit on a branch for hours. The review step is normally 10-20 minutes, not hours.
6. **Self-merge:** when CI is green and your `Review` comment is posted, merge your own PR yourself: `gh pr checks <pr> --watch && gh pr merge <pr> --squash --delete-branch`. Nobody waits for a human.
   - If it changes `contracts/`: open the `contract` issue first, @mention the affected owners, update the mocks in the same PR, then merge once CI is green. The other agents read open contract issues at the start of every task and adapt.
   - Never edit another area's folder; ask its owner in their issue instead.

## Moving cards on the board
Project number `2` (owner `andr3eee1`), project id `PVT_kwHOBNfT_84Bvh5N`, Status field id `PVTSSF_lAHOBNfT_84Bvh5NzhthySc`. Needs the `project` scope (`gh auth refresh -s project`).

Get an issue's project item id from its number:
```bash
N=12
ITEM=$(gh project item-list 2 --owner andr3eee1 --limit 500 --format json --jq ".items[] | select(.content.number == $N) | .id")
```
If it is empty, the issue is not on the board yet; add it with `ITEM=$(gh project item-add 2 --owner andr3eee1 --url https://github.com/andr3eee1/off-beat/issues/$N --format json --jq .id)`.

Set the Status:
```bash
# Todo
gh project item-edit --project-id PVT_kwHOBNfT_84Bvh5N --id "$ITEM" --field-id PVTSSF_lAHOBNfT_84Bvh5NzhthySc --single-select-option-id f75ad846
# In progress
gh project item-edit --project-id PVT_kwHOBNfT_84Bvh5N --id "$ITEM" --field-id PVTSSF_lAHOBNfT_84Bvh5NzhthySc --single-select-option-id 47fc9ee4
# Blocked
gh project item-edit --project-id PVT_kwHOBNfT_84Bvh5N --id "$ITEM" --field-id PVTSSF_lAHOBNfT_84Bvh5NzhthySc --single-select-option-id d23fbc38
# In review
gh project item-edit --project-id PVT_kwHOBNfT_84Bvh5N --id "$ITEM" --field-id PVTSSF_lAHOBNfT_84Bvh5NzhthySc --single-select-option-id fe1e5756
# Done
gh project item-edit --project-id PVT_kwHOBNfT_84Bvh5N --id "$ITEM" --field-id PVTSSF_lAHOBNfT_84Bvh5NzhthySc --single-select-option-id 98236657
```

## Talking to the other agents
The four agents run on four different machines and only meet through GitHub:
- **Contract changes:** never change a file in `contracts/` silently. Open an issue with the Contract change template (label `contract`), @mention every affected owner, update the mock in the same PR, and wait for an OK in the issue or in team chat.
- **Questions or requests for another area:** comment on that area's issue and @mention the owner.
- **Handoffs:** the PR description is the handoff note. Read the merged PRs of the areas you depend on before integrating.
- Anything urgent goes through the humans in team chat; agents only see GitHub when they next check.

## Gemini review
Optional and never blocking, and on top of your own review in "Finishing" step 4, never instead of it. You may add the label `gemini-review` to PRs that change a contract or integrate two areas, then merge as usual when CI is green. The team lead may review them later; if a review comment arrives, handle it in a follow-up issue in your area.

## Commands
- Python lint and format: `uvx ruff check .` and `uvx ruff format .`
- Python tests: `uv run pytest`
- Contracts check: `uvx check-jsonschema --schemafile contracts/<name>.schema.json contracts/mocks/<name>.mock.json`
- Web (once created): `pnpm install`, `pnpm dev`, `pnpm lint`, `pnpm build` inside `web/`
- Never commit `.env`, media files (`*.mp3`, `*.wav`, `*.mp4`) or generated output.
