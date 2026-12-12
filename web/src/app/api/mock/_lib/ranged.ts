import { createReadStream } from "node:fs";
import { stat } from "node:fs/promises";
import { Readable } from "node:stream";

// Answers a GET with HTTP Range support, like the real API's media endpoints,
// so audio and video players can seek. `body` is either bytes in memory or a
// file path.
export async function ranged(request: Request, body: Uint8Array<ArrayBuffer> | string, type: string): Promise<Response> {
  const size = typeof body === "string" ? (await stat(body)).size : body.byteLength;
  const slice = (start: number, end: number): BodyInit =>
    typeof body === "string"
      ? (Readable.toWeb(createReadStream(body, { start, end })) as ReadableStream)
      : new Blob([body.slice(start, end + 1)]);
  const headers: Record<string, string> = {
    "Content-Type": type,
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
      start = Math.max(0, size - parseInt(range[2], 10));
      end = size - 1;
    }
    if (start > end || start >= size) {
      return new Response(null, { status: 416, headers: { "Content-Range": `bytes */${size}` } });
    }
    return new Response(slice(start, end), {
      status: 206,
      headers: { ...headers, "Content-Range": `bytes ${start}-${end}/${size}`, "Content-Length": String(end - start + 1) },
    });
  }
  return new Response(slice(0, size - 1), { headers: { ...headers, "Content-Length": String(size) } });
}
