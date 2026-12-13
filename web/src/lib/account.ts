// My account: contracts/account.schema.json and section 9 of contracts/api.md.
import { adminFetch, type Page, type User } from "./admin";

export interface AccountJob {
  id: string;
  artist_name: string | null;
  track_title: string | null;
  status: "queued" | "analyzing" | "rendering" | "generating_copy" | "done" | "failed";
  progress: number;
  created_at: string;
  clip_count: number;
  url: string;
}

export interface AccountMatch {
  id: string;
  brief: string;
  length: 30 | 15 | 6;
  status: "queued" | "parsing_brief" | "ranking" | "cutting" | "syncing" | "quoting" | "done" | "failed";
  progress: number;
  created_at: string;
  track_count: number;
  url: string;
}

export const getAccount = () => adminFetch<{ user: User }>("/account");

export const renameAccount = (name: string) =>
  adminFetch<{ user: User }>("/account", { method: "PATCH", json: { name } });

export const changePassword = (current_password: string, new_password: string) =>
  adminFetch<void>("/account/password", { method: "POST", json: { current_password, new_password } });

const page = (path: string, cursor: string | null) =>
  `${path}?limit=20${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`;

export const getMyJobs = (cursor: string | null = null) => adminFetch<Page<AccountJob>>(page("/account/jobs", cursor));

export const getMyMatches = (cursor: string | null = null) =>
  adminFetch<Page<AccountMatch>>(page("/account/matches", cursor));

// Where a job's or match's results open on this site.
export const jobLink = (id: string) => `/studio?job=${encodeURIComponent(id)}`;
export const matchLink = (id: string) => `/studio?match=${encodeURIComponent(id)}`;

// After logging in, only ever go to a page of this site.
export function safeNext(next: string | null, fallback = "/account"): string {
  return next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/\\") ? next : fallback;
}
