import type { CalendarEntry, ClipTemplate } from "./types";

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
