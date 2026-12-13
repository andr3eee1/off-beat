// Uploads (POST /jobs, POST /brand/matches) go to the API through this
// site's own /backend. Next's rewrite copies a request body and keeps only
// its first 10 MB, and it answers 500 when the API refuses an upload early
// and closes the connection. So the two upload addresses are passed on here:
// the login is checked first, then the body streams through untouched.

const BACKEND = (process.env.BACKEND_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

// Headers that describe this hop, not the request.
const HOP = new Set(["connection", "keep-alive", "transfer-encoding", "upgrade", "host", "expect", "te", "trailer"]);

// As the rewrite does: the API still sees which site and scheme the browser used.
function forward(req: Request): Headers {
  const out = new Headers();
  req.headers.forEach((v, k) => {
    if (!HOP.has(k.toLowerCase())) out.set(k, v);
  });
  const url = new URL(req.url);
  if (!out.has("x-forwarded-host")) out.set("x-forwarded-host", req.headers.get("host") ?? url.host);
  if (!out.has("x-forwarded-proto")) out.set("x-forwarded-proto", url.protocol.replace(":", ""));
  return out;
}

function answer(res: Response): Response {
  const headers = new Headers();
  res.headers.forEach((v, k) => {
    if (!HOP.has(k.toLowerCase()) && k.toLowerCase() !== "content-encoding" && k.toLowerCase() !== "content-length") headers.append(k, v);
  });
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers });
}

const unreachable = () =>
  Response.json({ error: "Can't reach the API. Check that it is running.", code: "api_down" }, { status: 502 });

export async function passUpload(req: Request, path: string): Promise<Response> {
  const cookie = req.headers.get("cookie") ?? "";
  // No good login: answer at once, before a single byte of the upload is sent on.
  try {
    const me = await fetch(`${BACKEND}/auth/me`, { headers: { cookie }, cache: "no-store" });
    if (me.status === 401 || me.status === 403) return answer(me);
  } catch {
    return unreachable();
  }
  try {
    const res = await fetch(`${BACKEND}${path}`, {
      method: "POST",
      headers: forward(req),
      body: req.body,
      // Stream the body on as it arrives, no copy in memory.
      duplex: "half",
      cache: "no-store",
    } as RequestInit & { duplex: "half" });
    return answer(res);
  } catch {
    return unreachable();
  }
}
