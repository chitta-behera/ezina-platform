import type { NextConfig } from "next";

// The browser only ever talks to the console's own origin: /api/* is proxied to ezina-core, so the session cookie is
// first-party (httpOnly, SameSite=Lax) and no CORS is needed.
const CORE_API_URL = process.env.CORE_API_URL ?? "http://localhost:8001";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  reactStrictMode: true,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${CORE_API_URL}/api/:path*` }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "SAMEORIGIN" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        ],
      },
    ];
  },
};

export default nextConfig;
