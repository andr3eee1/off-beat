import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Admin area: the API answers on this site's own origin, so its session
  // cookie works without CORS. nginx does this in production; in dev this
  // rewrite does it. BACKEND_URL points at the API (default: local uvicorn).
  async rewrites() {
    const backend = (process.env.BACKEND_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
    return [{ source: "/backend/:path*", destination: `${backend}/:path*` }];
  },
  // The phone app's browser preview (Expo web, another port) calls the mock
  // API cross-origin. Allow it for the mock only; the real API sets its own
  // CORS. Done here and not in middleware, because middleware only passes
  // the first 10 MB of a request body on, which broke video uploads.
  async headers() {
    return [
      {
        source: "/api/mock/:path*",
        headers: [
          { key: "Access-Control-Allow-Origin", value: "*" },
          { key: "Access-Control-Allow-Methods", value: "GET, POST, OPTIONS" },
          { key: "Access-Control-Allow-Headers", value: "Content-Type, Range, Cache-Control" },
          { key: "Access-Control-Expose-Headers", value: "Content-Range, Content-Length, Accept-Ranges" },
        ],
      },
    ];
  },
};

export default nextConfig;
