import { NextResponse } from "next/server";
import doneJob from "../../../../../../../contracts/mocks/job_status.mock.json";
import type { CalendarEntry, Clip, ClipTemplate, JobStage, JobStatus } from "@/lib/types";

// Mock of `GET /jobs/{id}` from contracts/api.md. The job id created by the
// POST mock carries its creation time, so each poll can work out how far the
// fake pipeline has got and walk through every stage before landing on the
// finished job from contracts/mocks/job_status.mock.json.

const TIMELINE: { stage: JobStage; until: number; from: number; to: number }[] = [
  { stage: "queued", until: 1_500, from: 0, to: 5 },
  { stage: "analyzing", until: 5_000, from: 5, to: 30 },
  { stage: "rendering", until: 11_000, from: 30, to: 85 },
  { stage: "generating_copy", until: 14_000, from: 85, to: 99 },
];

export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const match = /^job_mock_([0-9a-z]+)(_ns)?$/.exec(id);
  if (!match) {
    return NextResponse.json({ detail: "job not found" }, { status: 404 });
  }

  const createdAt = parseInt(match[1], 36);
  const elapsed = Math.max(0, Date.now() - createdAt);

  let start = 0;
  for (const step of TIMELINE) {
    if (elapsed < step.until) {
      const ratio = (elapsed - start) / (step.until - start);
      const job: JobStatus = {
        id,
        status: step.stage,
        progress: Math.round(step.from + ratio * (step.to - step.from)),
        error: null,
        clips: [],
        calendar: [],
        export_zip_url: null,
      };
      return NextResponse.json(job);
    }
    start = step.until;
  }

  const base = doneJob as JobStatus;
  // Subtitles off: no lyrics were looked for, so karaoke clips are made as
  // photo dumps instead (pov_lyrics keeps only its POV caption).
  const noSubtitles = match[2] === "_ns";
  const clips = tenClips(base.clips).map((c) =>
    noSubtitles && c.template === "karaoke"
      ? { ...c, template: "photo_dump" as ClipTemplate, hashtags: c.hashtags.map((h) => (h === "#singalong" ? "#photodump" : h)) }
      : c,
  );
  const job: JobStatus = {
    ...base,
    id,
    clips,
    calendar: twoWeekPlan(base.calendar ?? [], clips),
    export_zip_url: `/jobs/${id}/export`,
  };
  return NextResponse.json(job);
}

// The contract mock only lists a couple of clips; the demo shows 10+, so pad
// the list with more clips of the same shape, cycling through the templates.
const TEMPLATES: ClipTemplate[] = [
  "pov_lyrics",
  "photo_dump",
  "drop_transition",
  "karaoke",
  "behind_the_scenes",
];

function tenClips(base: Clip[]): Clip[] {
  const clips = [...base];
  for (let i = clips.length; i < 10; i++) {
    const n = String(i + 1).padStart(2, "0");
    const template = TEMPLATES[i % TEMPLATES.length];
    clips.push({
      id: `clip_${n}`,
      template,
      url: `/clips/clip_${n}`,
      duration_sec: Math.round((7 + ((i * 3.7) % 13)) * 10) / 10,
      caption: CAPTIONS[i % CAPTIONS.length],
      hashtags: ["#newmusic", "#fyp", HASHTAGS[template]],
    });
  }
  return clips;
}

const CAPTIONS = [
  "Turn it up for the second verse.",
  "Shot every frame of this on one phone.",
  "Sing the chorus back to me.",
  "The night we finished this one.",
  "This beat lives in my head rent free.",
];

const HASHTAGS: Record<ClipTemplate, string> = {
  pov_lyrics: "#pov",
  photo_dump: "#photodump",
  drop_transition: "#beatdrop",
  karaoke: "#singalong",
  behind_the_scenes: "#bts",
};

// Keep the contract mock's entries and give every other clip a slot, spread
// over the 14 days and alternating platforms.
function twoWeekPlan(base: CalendarEntry[], clips: Clip[]): CalendarEntry[] {
  const plan = [...base];
  const planned = new Set(base.map((e) => e.clip_id));
  const usedDays = new Set(base.map((e) => e.day));
  const freeDays = Array.from({ length: 14 }, (_, i) => i + 1).filter((d) => !usedDays.has(d));
  const times = ["12:00", "18:30", "19:00", "21:00"];
  let n = 0;
  for (const clip of clips) {
    if (planned.has(clip.id)) continue;
    // Spread the extra posts evenly over the free days, leaving some rest days.
    const day = freeDays[Math.min(freeDays.length - 1, Math.round((n * freeDays.length) / 8))];
    plan.push({
      day,
      clip_id: clip.id,
      platform: n % 2 === 0 ? "instagram_reels" : "tiktok",
      best_time: times[n % times.length],
    });
    n += 1;
  }
  return plan.sort((a, b) => a.day - b.day);
}
