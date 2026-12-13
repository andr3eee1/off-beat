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

// An answer that wasn't OK, in words a person can act on (contracts/api.md:
// making jobs needs a login, other people's jobs are 404, 2 running at most).
export class ApiError extends Error {
  status: number;
  code: string | undefined;

  constructor(status: number, code: string | undefined, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function problem(res: Response, what: string, thing: string): Promise<never> {
  let code: string | undefined;
  let said = "";
  try {
    const body = (await res.json()) as { error?: string; code?: string; detail?: string };
    code = body.code;
    said = body.error || body.detail || "";
  } catch {
    // Not JSON: say what failed and the status.
  }
  if (res.status === 401) throw new ApiError(401, code ?? "no_session", "Your login ran out. Log in again.");
  if (res.status === 404) throw new ApiError(404, "not_found", `Not found: this ${thing} isn't in your account, or the link is wrong.`);
  if (res.status === 429 && code === "too_many_jobs")
    throw new ApiError(429, code, "You already have 2 jobs running; wait for one to finish.");
  if (res.status === 403 && code === "account_disabled")
    throw new ApiError(403, code, "This account is turned off. Ask an admin.");
  throw new ApiError(res.status, code, `${what} failed (${res.status})${said ? `: ${said}` : ""}`);
}

// The session cookie goes with every call that makes or reads jobs.
const send = (path: string, init: RequestInit = {}) => fetch(`${base}${path}`, { ...init, credentials: "include" });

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

  const res = await send("/jobs", { method: "POST", body: form });
  if (!res.ok) await problem(res, "Upload", "job");
  return (await res.json()) as JobStatus;
}

export async function getJob(id: string, signal?: AbortSignal): Promise<JobStatus> {
  const res = await send(`/jobs/${encodeURIComponent(id)}`, { cache: "no-store", signal });
  if (!res.ok) await problem(res, "Checking the job", "job");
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

  const res = await send("/brand/matches", { method: "POST", body: form });
  if (!res.ok) await problem(res, "Sending the brief", "brand match");
  return (await res.json()) as BrandMatchCreated;
}

export async function getBrandMatch(id: string, signal?: AbortSignal): Promise<BrandMatch> {
  const res = await send(`/brand/matches/${encodeURIComponent(id)}`, { cache: "no-store", signal });
  if (!res.ok) await problem(res, "Checking the match", "brand match");
  return (await res.json()) as BrandMatch;
}
