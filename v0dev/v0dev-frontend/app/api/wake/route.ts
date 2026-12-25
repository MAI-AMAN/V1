import { wake } from "@/lib/builder";

export const maxDuration = 60;

export async function POST(request: Request) {
  // Only this site's own pages may wake the builder, because its free hours are limited.
  if (request.headers.get("sec-fetch-site") !== "same-origin") return Response.json({ error: "Not allowed." }, { status: 403 });
  if (await wake()) return Response.json({ ok: true });
  return Response.json({ error: "The builder is resting right now. Try again later, or have a look at the example." }, { status: 503 });
}
