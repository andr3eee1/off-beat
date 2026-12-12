// Mirrors contracts/job_status.schema.json (same as web/src/lib/types.ts).
// Keep in sync with the contract.

export type JobStage = "queued" | "analyzing" | "rendering" | "generating_copy" | "done" | "failed";

export type ClipTemplate =
  | "pov_lyrics"
  | "photo_dump"
  | "drop_transition"
  | "karaoke"
  | "behind_the_scenes";

export interface Clip {
  id: string;
  template: ClipTemplate;
  url: string;
  duration_sec: number;
  caption: string;
  hashtags: string[];
}

export interface CalendarEntry {
  day: number;
  clip_id: string;
  platform: "tiktok" | "instagram_reels";
  best_time: string;
}

export interface JobStatus {
  id: string;
  status: JobStage;
  progress: number;
  error?: string | null;
  clips: Clip[];
  calendar?: CalendarEntry[];
  export_zip_url?: string | null;
}

export const TEMPLATE_LABELS: Record<ClipTemplate, string> = {
  pov_lyrics: "POV lyrics",
  photo_dump: "Beat photo dump",
  drop_transition: "Drop transition",
  karaoke: "Karaoke",
  behind_the_scenes: "Behind the scenes",
};

export const PLATFORM_LABELS: Record<CalendarEntry["platform"], string> = {
  tiktok: "TikTok",
  instagram_reels: "Reels",
};
