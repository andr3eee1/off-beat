import { createReadStream } from "node:fs";
import { readdir, stat } from "node:fs/promises";
import path from "node:path";
import { Readable } from "node:stream";

// Mock of `GET /clips/{id}` from contracts/api.md. Media files are never
// committed, so drop a few sample .mp4 files into `web/mock-clips/` (or point
// MOCK_CLIPS_DIR at a folder) and the mock cycles through them by clip number.
// Supports HTTP Range requests like the real endpoint, so the grid can play
// every clip at once.

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const CLIPS_DIR = process.env.MOCK_CLIPS_DIR || path.join(process.cwd(), "mock-clips");

async function sampleFiles(): Promise<string[]> {
  try {
    const names = await readdir(CLIPS_DIR);
    return names
      .filter((n) => n.toLowerCase().endsWith(".mp4"))
      .sort()
      .map((n) => path.join(CLIPS_DIR, n));
  } catch {
    return [];
  }
}

export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const files = await sampleFiles();
  if (files.length === 0) {
    return Response.json(
      { detail: `no sample clips: add .mp4 files to ${CLIPS_DIR}` },
      { status: 404 },
    );
  }

  const n = parseInt(/(\d+)$/.exec(id)?.[1] ?? "1", 10);
  const file = files[(Math.max(1, n) - 1) % files.length];
  const { size } = await stat(file);

  const headers: Record<string, string> = {
    "Content-Type": "video/mp4",
    "Accept-Ranges": "bytes",
    "Cache-Control": "no-store",
  };

  const range = /^bytes=(\d*)-(\d*)$/.exec(request.headers.get("range") ?? "");
  if (range && (range[1] || range[2])) {
    let start: number;
    let end: number;
    if (range[1]) {
      start = parseInt(range[1], 10);
      end = range[2] ? Math.min(parseInt(range[2], 10), size - 1) : size - 1;
    } else {
      // Suffix range: the last N bytes.
      start = Math.max(0, size - parseInt(range[2], 10));
      end = size - 1;
    }
    if (start > end || start >= size) {
      return new Response(null, { status: 416, headers: { "Content-Range": `bytes */${size}` } });
    }
    const body = Readable.toWeb(createReadStream(file, { start, end })) as ReadableStream;
    return new Response(body, {
      status: 206,
      headers: {
        ...headers,
        "Content-Range": `bytes ${start}-${end}/${size}`,
        "Content-Length": String(end - start + 1),
      },
    });
  }

  const body = Readable.toWeb(createReadStream(file)) as ReadableStream;
  return new Response(body, { headers: { ...headers, "Content-Length": String(size) } });
}
