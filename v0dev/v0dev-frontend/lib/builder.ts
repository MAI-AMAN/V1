import "server-only";

import { Sandbox } from "@vercel/sandbox";

/**
 * The free setup runs the builder in a Vercel Sandbox that sleeps when nobody uses it.
 * Vercel ends each session after 45 minutes, so an idle builder past RENEW_AFTER is restarted before new work.
 */
const RENEW_AFTER = 25 * 60;
const url = process.env.BUILDER_URL;
const name = process.env.BUILDER_SANDBOX;
const secret = process.env.BUILDER_SECRET ?? "";

interface Health {
  ok: boolean;
  busy: number;
  seconds: number;
}

async function health(): Promise<Health | null> {
  try {
    const response = await fetch(`${url}/health`, { cache: "no-store", signal: AbortSignal.timeout(4000) });
    return response.ok ? ((await response.json()) as Health) : null;
  } catch {
    return null;
  }
}

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Makes sure the builder is awake. Returns false if it can't be started, such as when the free hours are used up. */
export async function wake(): Promise<boolean> {
  if (!url || !secret) return false;
  const now = await health();
  if (now && (!name || now.busy > 0 || now.seconds < RENEW_AFTER)) return true;
  if (!name) return false;
  const giveUp = Date.now() + 50_000;
  // It may be in the middle of going to sleep, so a failed start is tried again.
  while (Date.now() < giveUp) {
    try {
      let sandbox = await Sandbox.get({ name, resume: !now });
      if (now) {
        await sandbox.stop();
        sandbox = await Sandbox.get({ name, resume: true });
      }
      // Two visitors can wake it at once. The script only lets one builder run.
      await sandbox.runCommand({
        cmd: "/srv/builder/start.sh",
        sudo: true,
        detached: true,
        env: { BUILDER_SECRET: secret, APP_ORIGIN: `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL}` },
      });
      for (let tries = 0; tries < 40; tries++) {
        if (await health()) return true;
        await pause(500);
      }
    } catch (problem) {
      console.error("The builder didn't start:", (problem as Error).message);
    }
    await pause(1500);
  }
  return false;
}

/** Called by the builder itself once nobody has used it for a while. */
export async function sleep(): Promise<void> {
  const now = await health();
  if (!name || !now || now.busy > 0) return;
  const sandbox = await Sandbox.get({ name, resume: false });
  await sandbox.stop();
}

export const isBuilder = (request: Request) => Boolean(secret) && request.headers.get("x-builder-secret") === secret;
