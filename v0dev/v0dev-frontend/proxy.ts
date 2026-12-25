import { type NextRequest, NextResponse } from "next/server";

/**
 * On Vercel, sends /api requests on to the builder running elsewhere. The secret proves they came through here.
 * On your own computer there is no BUILDER_URL, and next.config.ts passes them to the local builder instead.
 */
export function proxy(request: NextRequest) {
  const builder = process.env.BUILDER_URL;
  const secret = process.env.BUILDER_SECRET;
  if (!builder || !secret) {
    if (!process.env.VERCEL) return NextResponse.next();
    return NextResponse.json({ error: "Building isn't open here yet. Have a look at the example." }, { status: 503 });
  }
  // Someone without a cookie has no builds yet, so there's no need to wake the builder for an empty list.
  if (request.method === "GET" && request.nextUrl.pathname === "/api/jobs" && !request.cookies.has("__Host-v0dev")) {
    return NextResponse.json([], { headers: { "Cache-Control": "no-store" } });
  }
  const headers = new Headers(request.headers);
  headers.set("x-builder-secret", secret);
  // Vercel sets this itself, so a visitor can't make it up.
  headers.set("x-visitor", request.headers.get("x-real-ip") ?? "");
  const target = new URL(builder);
  target.pathname = request.nextUrl.pathname;
  target.search = request.nextUrl.search;
  return NextResponse.rewrite(target, { request: { headers } });
}

export const config = {
  matcher: [
    {
      source: "/api/((?!wake$|sleep$).*)",
      // Recordings never pass through here: a proxy would hold the whole file in memory.
      missing: [{ type: "header", key: "content-type", value: "multipart/form-data.*" }],
    },
  ],
};
