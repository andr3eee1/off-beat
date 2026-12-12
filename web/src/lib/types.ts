// Mirrors contracts/job_status.schema.json. Keep in sync with the contract.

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

// SyncScout (brand track matching), from the #157 contract:
// `POST /brand/matches` answers with the id of the match it started.
export type BrandLength = 30 | 15 | 6;

export interface BrandMatchCreated {
  match_id: string;
}
