import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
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
