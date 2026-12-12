import Constants from "expo-constants";
import { Platform } from "react-native";
import type { JobStatus } from "./types";

// Where the Off Beat API lives. EXPO_PUBLIC_API_URL wins (a deployed API).
// Otherwise the app uses the website's mock API on the same laptop as the
// Expo server, port 3471, so a phone on the same Wi-Fi needs no setup.
function apiBase(): string {
  const fromEnv = process.env.EXPO_PUBLIC_API_URL;
  if (fromEnv) return fromEnv.replace(/\/$/, "");
  const host = Constants.expoConfig?.hostUri?.split(":")[0] ?? "localhost";
  return `http://${host}:3471/api/mock`;
}

export const API_BASE = apiBase();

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

  const res = await fetch(`${API_BASE}/jobs`, { method: "POST", body: form });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`Upload failed (${res.status})${detail ? `: ${detail}` : ""}`);
  }
  return (await res.json()) as JobStatus;
}

export async function getJob(id: string): Promise<JobStatus> {
  const res = await fetch(`${API_BASE}/jobs/${encodeURIComponent(id)}`, {
    headers: { "Cache-Control": "no-store" },
  });
  if (!res.ok) throw new Error(`Couldn't check the job (${res.status})`);
  return (await res.json()) as JobStatus;
}
