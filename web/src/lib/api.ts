import type { BrandLength, BrandMatch, BrandMatchCreated, JobStatus } from "./types";

// Base URL of the FastAPI orchestrator. When unset, the app talks to the
// built-in mock under /api/mock so the UI works before the API is ready.
export const API_BASE = (process.env.NEXT_PUBLIC_API_URL || "/api/mock").replace(/\/$/, "");

// Logged in, every call goes through the site's own /backend instead: the
// session cookie rides along, so the API saves the job or match to the
// account (contracts/api.md, "What is mine"), and the job is then followed on
// that same API. Logged out, nothing changes.
const ACCOUNT_BASE = (process.env.NEXT_PUBLIC_ADMIN_API || "/backend").replace(/\/$/, "");
let base = API_BASE;

export function setAccountApi(loggedIn: boolean) {
  base = loggedIn ? ACCOUNT_BASE : API_BASE;
}

// Urls from the API are paths like `/clips/clip_01` or `/jobs/{id}/export`;
// resolve them against the API base so the browser hits the right server.
export function apiUrl(url: string): string {
  if (/^https?:\/\//.test(url)) return url;
  return `${base}${url.startsWith("/") ? "" : "/"}${url}`;
}

export const clipSrc = apiUrl;

export interface CreateJobInput {
  audio: File;
  media: File[];
  artistName?: string;
  trackTitle?: string;
  // Optional release artwork or tour poster every clip ends on.
  poster?: File;
  // Lyrics on the clips (contracts/api.md, POST /jobs). Default on.
  subtitles?: boolean;
}

export async function createJob(input: CreateJobInput): Promise<JobStatus> {
  const form = new FormData();
  form.append("audio", input.audio);
  for (const file of input.media) form.append("media", file);
  if (input.artistName) form.append("artist_name", input.artistName);
  if (input.trackTitle) form.append("track_title", input.trackTitle);
  if (input.poster) form.append("poster", input.poster);
  // Without the field the API keeps subtitles on, so only "false" changes anything.
  if (input.subtitles !== undefined) form.append("subtitles", input.subtitles ? "true" : "false");

  const res = await fetch(`${base}/jobs`, { method: "POST", body: form });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`POST /jobs failed (${res.status})${detail ? `: ${detail}` : ""}`);
  }
  return (await res.json()) as JobStatus;
}

export async function getJob(id: string, signal?: AbortSignal): Promise<JobStatus> {
  const res = await fetch(`${base}/jobs/${encodeURIComponent(id)}`, {
    cache: "no-store",
    signal,
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`GET /jobs/${id} failed (${res.status})${detail ? `: ${detail}` : ""}`);
  }
  return (await res.json()) as JobStatus;
}

export interface CreateBrandMatchInput {
  brief: string;
  length: BrandLength;
  adVideo?: File;
}

// SyncScout: send a brand brief, get back the id of the match it started.
export async function createBrandMatch(input: CreateBrandMatchInput): Promise<BrandMatchCreated> {
  const form = new FormData();
  form.append("brief", input.brief);
  form.append("length", String(input.length));
  if (input.adVideo) form.append("ad_video", input.adVideo);

  const res = await fetch(`${base}/brand/matches`, { method: "POST", body: form });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`POST /brand/matches failed (${res.status})${detail ? `: ${detail}` : ""}`);
  }
  return (await res.json()) as BrandMatchCreated;
}

export async function getBrandMatch(id: string, signal?: AbortSignal): Promise<BrandMatch> {
  const res = await fetch(`${base}/brand/matches/${encodeURIComponent(id)}`, {
    cache: "no-store",
    signal,
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`GET /brand/matches/${id} failed (${res.status})${detail ? `: ${detail}` : ""}`);
  }
  return (await res.json()) as BrandMatch;
}
