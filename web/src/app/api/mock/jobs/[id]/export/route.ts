import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import type { JobStatus } from "@/lib/types";
import { GET as getJob } from "../route";

// Mock of `GET /jobs/{id}/export` from contracts/api.md: a zip with every
// clip as an .mp4 plus copy_and_calendar.json. Clip files come from the same
// sample folder as the /clips mock; without samples the zip still has the
// json, so the button can be tried end to end.

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const CLIPS_DIR = process.env.MOCK_CLIPS_DIR || path.join(process.cwd(), "mock-clips");

export async function GET(request: Request, ctx: { params: Promise<{ id: string }> }) {
  const res = await getJob(request, ctx);
  if (!res.ok) return res;
  const job = (await res.json()) as JobStatus;
  if (job.status !== "done") {
    return Response.json({ detail: "job is not done yet" }, { status: 409 });
  }

  const samples = await sampleFiles();
  const entries: ZipEntry[] = [];
  if (samples.length > 0) {
    for (const [i, clip] of job.clips.entries()) {
      const n = parseInt(/(\d+)$/.exec(clip.id)?.[1] ?? String(i + 1), 10);
      const data = await readFile(samples[(Math.max(1, n) - 1) % samples.length]);
      entries.push({ name: `${clip.id}.mp4`, data });
    }
  }
  const copy = {
    job_id: job.id,
    clips: job.clips.map(({ id, template, duration_sec, caption, hashtags }) => ({
      id,
      file: samples.length > 0 ? `${id}.mp4` : null,
      template,
      duration_sec,
      caption,
      hashtags,
    })),
    calendar: job.calendar ?? [],
  };
  entries.push({
    name: "copy_and_calendar.json",
    data: Buffer.from(JSON.stringify(copy, null, 2)),
  });

  const zip = buildZip(entries);
  return new Response(new Uint8Array(zip), {
    headers: {
      "Content-Type": "application/zip",
      "Content-Disposition": `attachment; filename="off-beat-${job.id}.zip"`,
      "Content-Length": String(zip.length),
      "Cache-Control": "no-store",
    },
  });
}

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

// Minimal zip writer (stored, no compression: mp4 does not shrink anyway).

interface ZipEntry {
  name: string;
  data: Buffer;
}

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

function crc32(buf: Buffer): number {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function buildZip(entries: ZipEntry[]): Buffer {
  const locals: Buffer[] = [];
  const centrals: Buffer[] = [];
  let offset = 0;

  for (const { name, data } of entries) {
    const nameBuf = Buffer.from(name, "utf8");
    const crc = crc32(data);

    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4); // version needed
    local.writeUInt16LE(0x0800, 6); // utf-8 names
    local.writeUInt16LE(0, 8); // stored
    local.writeUInt32LE(0, 10); // time + date
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(data.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(nameBuf.length, 26);
    local.writeUInt16LE(0, 28);
    locals.push(local, nameBuf, data);

    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(20, 4); // version made by
    central.writeUInt16LE(20, 6); // version needed
    central.writeUInt16LE(0x0800, 8);
    central.writeUInt16LE(0, 10);
    central.writeUInt32LE(0, 12);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(data.length, 20);
    central.writeUInt32LE(data.length, 24);
    central.writeUInt16LE(nameBuf.length, 28);
    central.writeUInt32LE(offset, 42);
    centrals.push(central, nameBuf);

    offset += local.length + nameBuf.length + data.length;
  }

  const centralSize = centrals.reduce((sum, b) => sum + b.length, 0);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(entries.length, 8);
  end.writeUInt16LE(entries.length, 10);
  end.writeUInt32LE(centralSize, 12);
  end.writeUInt32LE(offset, 16);

  return Buffer.concat([...locals, ...centrals, end]);
}
