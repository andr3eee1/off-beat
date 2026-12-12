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

// Mirrors contracts/brand_match.schema.json (`GET /brand/matches/{id}`).
export type BrandMatchStage =
  | "queued"
  | "parsing_brief"
  | "ranking"
  | "cutting"
  | "syncing"
  | "quoting"
  | "done"
  | "failed";

export interface ParsedBrief {
  moods: string[];
  energy: "low" | "medium" | "high";
  vocals: "female" | "male" | "instrumental" | "any";
  genres_excluded: string[];
  lyric_exclusions: string[];
  category: string | null;
  territories: string[];
  media: ("tv" | "online" | "social" | "radio" | "cinema")[];
  months: number;
  exclusive: boolean;
  length: BrandLength;
}

export interface TrackFlag {
  kind: "lyrics" | "licence" | "genre";
  severity: "block" | "warn";
  detail: string;
  at_sec?: number;
}

export interface QuoteSplit {
  party: string;
  role: "master" | "writer" | "publisher";
  percent: number;
  amount_eur: number;
}

export interface Quote {
  fee_eur: number;
  breakdown: {
    base_eur: number;
    territory: number;
    media: number;
    term: number;
    length: number;
    exclusive: number;
  };
  splits: QuoteSplit[];
}

export interface TrackMatch {
  track_id: string;
  title: string;
  artist: string;
  rank: number;
  reasons: string[];
  flags: TrackFlag[];
  cuts: Partial<Record<"30" | "15" | "6", string>>;
  synced_video_url?: string | null;
  quote: Quote | null;
  licence_text: string | null;
}

export interface BrandMatch {
  match_id: string;
  status: BrandMatchStage;
  progress: number;
  error: string | null;
  parsed_brief: ParsedBrief | null;
  results: TrackMatch[];
}
