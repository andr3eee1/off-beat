import { readdir } from "node:fs/promises";
import path from "node:path";
import { ranged } from "../../../../../../_lib/ranged";

// Mock of `GET /brand/matches/{id}/tracks/{track_id}/video`: the ad with the
// track on it. Media files are never committed, so this plays the first .mp4
// in `web/mock-clips/` (or MOCK_CLIPS_DIR), like the clip mock does.

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const CLIPS_DIR = process.env.MOCK_CLIPS_DIR || path.join(process.cwd(), "mock-clips");

export async function GET(request: Request) {
  const names = await readdir(CLIPS_DIR).catch(() => [] as string[]);
  const first = names.filter((n) => n.toLowerCase().endsWith(".mp4")).sort()[0];
  if (!first) {
    return Response.json({ detail: `no sample video: add an .mp4 file to ${CLIPS_DIR}` }, { status: 404 });
  }
  return ranged(request, path.join(CLIPS_DIR, first), "video/mp4");
}
