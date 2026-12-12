import { NextResponse, type NextRequest } from "next/server";

// The phone app's browser preview (Expo web, another port) calls this mock
// API cross-origin. Let it, for the mock only: the real API sets its own CORS.
const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Range, Cache-Control",
  // Players seeking through clips and cuts need to read these.
  "Access-Control-Expose-Headers": "Content-Range, Content-Length, Accept-Ranges",
};

export function middleware(request: NextRequest) {
  if (request.method === "OPTIONS") {
    return new NextResponse(null, { status: 204, headers: { ...CORS, "Access-Control-Max-Age": "600" } });
  }
  const response = NextResponse.next();
  for (const [k, v] of Object.entries(CORS)) response.headers.set(k, v);
  return response;
}

export const config = {
  matcher: "/api/mock/:path*",
};
