import type { NextConfig } from "next";

const api = `http://127.0.0.1:${process.env.API_PORT ?? 8787}`;
// On Vercel the builder runs elsewhere, and recordings go straight to it.
const builder = process.env.BUILDER_URL ? new URL(process.env.BUILDER_URL).origin : "";
const hosted = Boolean(builder || process.env.VERCEL);
const site = process.env.APP_ORIGIN ? new URL(process.env.APP_ORIGIN).hostname : null;
const hosts = ["localhost", "127.0.0.1", ...(site ? [site] : [])].map((host) => host.replaceAll(".", "\\.")).join("|");
const dev = process.env.NODE_ENV === "development";

// Limits what a page of this app can load or contact, so a mistake can't leak the person's key.
const policy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "media-src 'self' blob:",
  `connect-src 'self'${builder ? ` ${builder}` : ""}${dev ? " ws://localhost:* ws://127.0.0.1:*" : ""}`,
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const nextConfig: NextConfig = {
  devIndicators: false,
  env: { NEXT_PUBLIC_BUILDER_URL: builder },
  poweredByHeader: false,
  images: { unoptimized: true },
  // Converting a long recording can take longer than the default 30 seconds.
  // Uploads over the default 10 MB would be cut off and never finish. The builder allows 200 MB.
  experimental: { proxyTimeout: 180_000, proxyClientMaxBodySize: "210mb" },
  async headers() {
    return [
      {
        // The builder sets its own, stricter headers on /api.
        source: "/((?!api/).*)",
        headers: [
          { key: "Content-Security-Policy", value: policy },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), display-capture=(self)" },
        ],
      },
    ];
  },
  async rewrites() {
    // proxy.ts does this on Vercel.
    if (hosted) return [];
    // Only known addresses reach the builder. A site that points its own name at this computer gets a 404.
    return [{ source: "/api/:path*", has: [{ type: "host", value: `(${hosts})` }], destination: `${api}/api/:path*` }];
  },
};

export default nextConfig;
