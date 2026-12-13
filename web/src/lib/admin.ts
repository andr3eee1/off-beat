// Accounts and admin client. Mirrors contracts/account.schema.json,
// contracts/admin.schema.json and sections 8 to 10 of contracts/api.md. Every
// call goes to the API on this site's own origin
// (`/backend`, proxied by nginx in production and a Next.js rewrite in dev),
// so the httpOnly session cookie is sent without CORS.

export const ADMIN_API = (process.env.NEXT_PUBLIC_ADMIN_API || "/backend").replace(/\/$/, "");

export type Role = "user" | "admin";

export interface AdminUser {
  id: string;
  email: string;
  name: string;
  role: Role;
  created_at: string;
  last_login_at: string | null;
  disabled: boolean;
  // Only in the admin users list.
  job_count?: number;
}

export type User = AdminUser;

export type JobKind = "clips" | "brand_match";
export type AdminJobStatus =
  | "queued"
  | "analyzing"
  | "rendering"
  | "generating_copy"
  | "parsing_brief"
  | "ranking"
  | "cutting"
  | "syncing"
  | "quoting"
  | "done"
  | "failed";

export interface AdminJob {
  id: string;
  kind: JobKind;
  artist_name: string | null;
  track_title: string | null;
  status: AdminJobStatus;
  progress: number;
  error: string | null;
  attempt: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  duration_sec: number | null;
  stage_sec: { analysis?: number | null; render?: number | null; copy?: number | null };
  clip_count: number;
  // The account it was sent from, or null when sent logged out.
  owner?: { id: string; email: string } | null;
}

export interface AdminClip {
  id: string;
  template: string;
  url: string;
  duration_sec: number;
  caption: string;
  hashtags: string[];
}

export interface JobDetail extends AdminJob {
  clips: AdminClip[];
  log_tail: { audio: string[]; render: string[] };
}

export interface Queue {
  max_jobs: number;
  running: AdminJob[];
  queued: AdminJob[];
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface Stats {
  jobs_total: number;
  jobs_24h: number;
  failed_24h: number;
  avg_job_sec_24h: number | null;
  queue_length: number;
  storage_used_bytes: number;
  disk_free_bytes: number;
  gpu: { name: string } | null;
  uptime_sec: number;
  version: string;
}

export interface Invite {
  code: string;
  email: string | null;
  created_by: string;
  created_at: string;
  expires_at: string;
}

export type AuditAction =
  | "login"
  | "login_failed"
  | "logout"
  | "register"
  | "invite_created"
  | "invite_revoked"
  | "user_disabled"
  | "user_enabled"
  | "job_cancelled"
  | "job_retried"
  | "job_deleted"
  | "user_promoted"
  | "user_demoted"
  | "password_changed"
  | "password_reset";

export interface AuditEntry {
  at: string;
  user_email: string | null;
  action: AuditAction;
  target: string | null;
  ip: string | null;
}

export const FINAL: AdminJobStatus[] = ["done", "failed"];

// What the API said went wrong: `message` can be shown as it is, `code` is
// for the app (contracts: `{error, code}`).
export class AdminError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string | null,
    readonly retryAfter: number | null = null,
  ) {
    super(message);
    this.name = "AdminError";
  }
}

export async function adminFetch<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init;
  let res: Response;
  try {
    res = await fetch(`${ADMIN_API}${path}`, {
      ...rest,
      credentials: "include",
      cache: "no-store",
      headers: { ...(json !== undefined ? { "Content-Type": "application/json" } : {}), ...rest.headers },
      body: json !== undefined ? JSON.stringify(json) : rest.body,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new AdminError("Can't reach the server. Check that the API is running.", 0, null);
  }
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const retry = Number(res.headers.get("Retry-After")) || null;
    const message =
      (body && typeof body.error === "string" && body.error) ||
      (res.status >= 500 ? "The server ran into a problem. Try again." : `Request failed (${res.status}).`);
    // The session ran out while a page that needs one was open: back to the
    // login page, which brings the user back here after.
    if (body?.code === "no_session" && !path.startsWith("/auth/") && typeof window !== "undefined") {
      const here = `${window.location.pathname}${window.location.search}`;
      window.location.assign(`/login?next=${encodeURIComponent(here)}`);
    }
    throw new AdminError(message, res.status, body?.code ?? null, retry);
  }
  return body as T;
}

// ---------- job output (GET /admin/jobs/{id}/output) ----------

export type OutputKind = "log" | "output" | "record" | "media";

export interface OutputFile {
  name: string;
  kind: OutputKind;
  size_bytes: number;
  modified_at: string;
}

// A file's address: its name goes in as it is, slashes included, with each
// part escaped.
export function outputUrl(id: string, name: string, tail?: number): string {
  const path = name.split("/").map(encodeURIComponent).join("/");
  return `${ADMIN_API}/admin/jobs/${encodeURIComponent(id)}/output/${path}${tail ? `?tail=${tail}` : ""}`;
}

// A text file of the output, with the same errors as adminFetch.
export async function outputText(id: string, name: string, tail?: number, signal?: AbortSignal): Promise<string> {
  let res: Response;
  try {
    res = await fetch(outputUrl(id, name, tail), { credentials: "include", cache: "no-store", signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new AdminError("Can't reach the server. Check that the API is running.", 0, null);
  }
  if (res.ok) return res.text();
  const body = await res.json().catch(() => null);
  if (body?.code === "no_session") {
    window.location.assign(`/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`);
  }
  const message =
    (body && typeof body.error === "string" && body.error) ||
    (res.status >= 500 ? "The server ran into a problem. Try again." : `Request failed (${res.status}).`);
  throw new AdminError(message, res.status, body?.code ?? null);
}

export const errorText = (err: unknown) => (err instanceof Error ? err.message : "Something went wrong.");

// ---------- formatting ----------

export function seconds(sec: number | null | undefined): string {
  if (sec === null || sec === undefined) return "–";
  if (sec < 60) return `${sec < 10 ? sec.toFixed(1) : Math.round(sec)} s`;
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  if (m < 60) return `${m} min ${s ? `${s} s` : ""}`.trim();
  const h = Math.floor(m / 60);
  return h < 48 ? `${h} h ${m % 60} min` : `${Math.floor(h / 24)} days ${h % 24} h`;
}

export function bytes(n: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1000 && i < units.length - 1) {
    v /= 1000;
    i += 1;
  }
  return `${v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)} ${units[i]}`;
}

export function when(iso: string | null): string {
  if (!iso) return "–";
  const d = new Date(iso);
  const diff = (Date.now() - d.getTime()) / 1000;
  if (diff >= 0 && diff < 60) return "just now";
  if (diff >= 0 && diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff >= 0 && diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  return d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export const STATUS_LABEL: Record<AdminJobStatus, string> = {
  queued: "Queued",
  analyzing: "Listening",
  rendering: "Rendering",
  generating_copy: "Writing captions",
  parsing_brief: "Reading the brief",
  ranking: "Ranking tracks",
  cutting: "Cutting",
  syncing: "Syncing to the ad",
  quoting: "Pricing",
  done: "Done",
  failed: "Failed",
};

export const jobName = (j: AdminJob) =>
  j.kind === "brand_match"
    ? `Brand match${j.track_title ? `: ${j.track_title}` : ""}`
    : [j.artist_name, j.track_title].filter(Boolean).join(" – ") || "Untitled track";
