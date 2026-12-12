import { ranged } from "../../../../../../../_lib/ranged";

// Mock of `GET /brand/matches/{id}/tracks/{track_id}/cuts/{length}`: a made-up
// loop (kick, hat and a chord) of the asked length, a different key per
// track, so every play button has something to play. Like the API's mock,
// which serves a tone for every cut.

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const SR = 22_050;
const LENGTHS = ["30", "15", "6"];

export async function GET(
  request: Request,
  { params }: { params: Promise<{ id: string; track: string; length: string }> },
) {
  const { track, length } = await params;
  if (!LENGTHS.includes(length)) return Response.json({ detail: "no such cut" }, { status: 404 });
  const n = parseInt(/(\d+)$/.exec(track)?.[1] ?? "1", 10);
  return ranged(request, loop(Number(length), n), "audio/wav");
}

function loop(seconds: number, n: number): Uint8Array<ArrayBuffer> {
  const count = Math.round(seconds * SR);
  const root = 196 * Math.pow(2, ((n * 5) % 12) / 12);
  const beat = 60 / (100 + n * 6);
  const data = new Int16Array(count);
  for (let i = 0; i < count; i++) {
    const t = i / SR;
    const inBeat = t % beat;
    const kick = Math.sin(2 * Math.PI * (45 + 80 * Math.exp(-30 * inBeat)) * inBeat) * Math.exp(-8 * inBeat);
    const hatT = (t + beat / 2) % beat;
    const hat = (Math.random() * 2 - 1) * Math.exp(-60 * hatT) * 0.25;
    const pad = [1, 1.26, 1.5].reduce((s, r) => s + Math.sin(2 * Math.PI * root * r * t), 0) * 0.08;
    const fade = Math.min(1, t / 0.05, (seconds - t) / 0.3);
    data[i] = Math.max(-1, Math.min(1, (kick * 0.6 + hat + pad) * fade)) * 32_000;
  }
  const out = new Uint8Array(44 + data.byteLength);
  const v = new DataView(out.buffer);
  const text = (at: number, s: string) => [...s].forEach((c, k) => v.setUint8(at + k, c.charCodeAt(0)));
  text(0, "RIFF");
  v.setUint32(4, 36 + data.byteLength, true);
  text(8, "WAVEfmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true);
  v.setUint16(22, 1, true);
  v.setUint32(24, SR, true);
  v.setUint32(28, SR * 2, true);
  v.setUint16(32, 2, true);
  v.setUint16(34, 16, true);
  text(36, "data");
  v.setUint32(40, data.byteLength, true);
  out.set(new Uint8Array(data.buffer), 44);
  return out;
}
