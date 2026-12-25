import { isBuilder, sleep } from "@/lib/builder";

export const maxDuration = 60;

export async function POST(request: Request) {
  if (!isBuilder(request)) return Response.json({ error: "Not allowed." }, { status: 403 });
  await sleep();
  return Response.json({ ok: true });
}
