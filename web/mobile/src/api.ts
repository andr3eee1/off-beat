import Constants from "expo-constants";
import { Platform } from "react-native";
import { load, save } from "./store";
import type { JobStatus } from "./types";

// Where the Off Beat API lives. EXPO_PUBLIC_API_URL wins (a deployed API,
// for example http://<server>/backend). Otherwise the app uses the website on
// the same laptop as the Expo server, port 3471, whose /backend passes calls
// on to the local API, so a phone on the same Wi-Fi needs no setup.
function apiBase(): string {
  const fromEnv = process.env.EXPO_PUBLIC_API_URL;
  if (fromEnv) return fromEnv.replace(/\/$/, "");
  const host = Constants.expoConfig?.hostUri?.split(":")[0] ?? "localhost";
  return `http://${host}:3471/backend`;
}

export const API_BASE = apiBase();

// The website that goes with that API, for "Create an account".
export const SITE_URL = API_BASE.replace(/\/(backend|api)$/, "");

// An answer from the API that wasn't OK, with its {error, code} when it sent one.
export class ApiError extends Error {
  status: number;
  code: string | undefined;

  constructor(status: number, code: string | undefined, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function fail(res: Response, fallback: string): Promise<never> {
  let code: string | undefined;
  let message = fallback;
  try {
    const body = (await res.json()) as { error?: string; code?: string; detail?: string };
    code = body.code;
    message = body.error || body.detail || fallback;
  } catch {
    // Not JSON: keep the fallback.
  }
  throw new ApiError(res.status, code, message);
}

// The login (contracts/api.md, "Accounts") is the API's session cookie. The
// app keeps its value and sends it itself on every call, the video player and
// the zip download included, so it works the same on iPhone, Android and in a
// browser, and survives a restart.
const COOKIE = "offbeat_session";
let session: string | undefined = load().session;

export function sessionHeaders(): Record<string, string> {
  return session ? { Cookie: `${COOKIE}=${session}` } : {};
}

function remember(res: Response) {
  const raw = res.headers.get("set-cookie") ?? "";
  const m = raw.match(new RegExp(`${COOKIE}=([^;,\\s]*)`));
  if (m && m[1]) {
    session = m[1];
    save({ session });
  }
}

export function forgetSession() {
  session = undefined;
  save({ session: undefined });
}

export interface Account {
  id: string;
  email: string;
  name: string;
  role: "user" | "admin";
}

const call = (path: string, init: RequestInit = {}) =>
  fetch(`${API_BASE}${path}`, {
    ...init,
    credentials: "include",
    headers: { ...sessionHeaders(), ...(init.headers as Record<string, string> | undefined) },
  });

// Who is logged in, or null. Network trouble throws, so it isn't taken for a logout.
export async function getMe(): Promise<Account | null> {
  const res = await call("/auth/me", { headers: { "Cache-Control": "no-store" } });
  if (res.status === 401 || res.status === 403) {
    forgetSession();
    return null;
  }
  if (!res.ok) await fail(res, `Couldn't reach Off Beat (${res.status})`);
  remember(res);
  return ((await res.json()) as { user: Account }).user;
}

export async function login(email: string, password: string): Promise<Account> {
  const res = await call("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) {
    if (res.status === 401) throw new ApiError(401, "bad_login", "That email and password don't match an account.");
    if (res.status === 429) throw new ApiError(429, "too_many_tries", "Too many tries. Wait a few minutes, then try again.");
    if (res.status === 403) throw new ApiError(403, "account_disabled", "This account is turned off. Ask an admin.");
    await fail(res, `Couldn't log in (${res.status})`);
  }
  remember(res);
  return ((await res.json()) as { user: Account }).user;
}

export async function logout() {
  await call("/auth/logout", { method: "POST" }).catch(() => {});
  forgetSession();
}

// Clip and export urls come back as paths; resolve them against the API.
export function apiUrl(url: string): string {
  if (/^https?:\/\//.test(url)) return url;
  return `${API_BASE}${url.startsWith("/") ? "" : "/"}${url}`;
}

export interface PickedFile {
  uri: string;
  name: string;
  type: string;
  size?: number;
}

export interface CreateJobInput {
  audio: PickedFile;
  media: PickedFile[];
  artistName?: string;
  trackTitle?: string;
  // Optional release artwork or tour poster every clip ends on.
  poster?: PickedFile;
}

// On a phone, React Native's FormData sends a file given as { uri, name,
// type }. In a browser (the web preview) it needs the file's actual bytes.
async function appendFile(form: FormData, field: string, f: PickedFile) {
  if (Platform.OS === "web") {
    const blob = await (await fetch(f.uri)).blob();
    form.append(field, new File([blob], f.name, { type: f.type }));
    return;
  }
  form.append(field, { uri: f.uri, name: f.name, type: f.type } as unknown as Blob);
}

export async function createJob(input: CreateJobInput): Promise<JobStatus> {
  const form = new FormData();
  await appendFile(form, "audio", input.audio);
  for (const f of input.media) await appendFile(form, "media", f);
  if (input.artistName) form.append("artist_name", input.artistName);
  if (input.trackTitle) form.append("track_title", input.trackTitle);
  if (input.poster) await appendFile(form, "poster", input.poster);

  const res = await call("/jobs", { method: "POST", body: form });
  if (!res.ok) {
    if (res.status === 401) forgetSession();
    if (res.status === 429 && (await res.clone().json().catch(() => ({}))).code === "too_many_jobs") {
      throw new ApiError(429, "too_many_jobs", "You already have 2 jobs running. Wait for one to finish");
    }
    await fail(res, `Upload failed (${res.status})`);
  }
  return (await res.json()) as JobStatus;
}

export async function getJob(id: string): Promise<JobStatus> {
  const res = await call(`/jobs/${encodeURIComponent(id)}`, { headers: { "Cache-Control": "no-store" } });
  if (res.status === 404) throw new ApiError(404, "not_found", "Not found: this job isn't in your account.");
  if (!res.ok) await fail(res, `Couldn't check the job (${res.status})`);
  return (await res.json()) as JobStatus;
}
