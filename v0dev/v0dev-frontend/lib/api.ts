import { useCallback, useEffect, useRef, useState } from "react";

import { readKey } from "@/lib/key";

export type Status = "queued" | "running" | "asking" | "done" | "failed";

export interface Version {
  number: number;
  label: string;
  model: string | null;
  score: number | null;
  parts: { structure: number; colour: number; length: number } | null;
}

export interface Question {
  id: string;
  question: string;
  options: string[];
}

export interface JobSummary {
  id: string;
  title: string;
  mode: "video" | "prompt";
  status: Status;
  created: number;
  current: number | null;
}

export interface Job extends JobSummary {
  prompt: string;
  step: string;
  error: string | null;
  /** What the person can fix: a rejected key, or a used-up limit. */
  problem?: "key" | "limit" | null;
  questions: Question[];
  answers: Record<string, string>;
  versions: Version[];
  reference: boolean;
  task: "video" | "plan" | "build" | "change";
  instruction?: string;
  /** The first version while it is being written. Positions are in page pixels, over the recording. */
  live?: Live | null;
}

export interface Live {
  id: string;
  /** False until there is something to see. */
  started: boolean;
  /** True once the whole page has been sent. */
  finished: boolean;
  top: number;
  bottom: number;
  height: number;
}

export const isBusy = (status: Status) => status === "queued" || status === "running";
export const imageUrl = (id: string, name: string) => `/api/jobs/${id}/image/${name}`;
export const liveUrl = (id: string, live: string) => `/api/jobs/${id}/live/${live}`;
export const pageUrl = (id: string, number: number) => `/api/jobs/${id}/page/${number}`;

/** Set only when the web app and the builder run on different servers. */
const BUILDER = process.env.NEXT_PUBLIC_BUILDER_URL ?? "";
const isLocal = () => ["localhost", "127.0.0.1"].includes(window.location.hostname);
const unreachable = () =>
  isLocal() ? "Can't reach the builder. Check that it's running." : "The builder is offline right now. Try again in a few minutes.";

export class RequestError extends Error {
  constructor(message: string, readonly status = 0) {
    super(message);
  }
}

let waking: Promise<void> | null = null;

/** The hosted builder sleeps when nobody uses it. Starting it takes a few seconds. */
function wake() {
  waking ??= send<{ ok: true }>("/api/wake", { method: "POST" }, { canWake: false, patience: 90_000 })
    .then(() => undefined)
    .finally(() => {
      waking = null;
    });
  return waking;
}

const request = <T>(path: string, init?: RequestInit, options?: Options) => send<T>(`/api/jobs${path}`, init, options);

interface Options {
  canWake?: boolean;
  /** How long to wait for a reply, in milliseconds. Uploads have no limit. */
  patience?: number;
  /** Set when asking twice does no harm, so a lost request is simply sent again. */
  repeat?: boolean;
}

async function send<T>(url: string, init: RequestInit = {}, options: Options = {}, tries = 1): Promise<T> {
  const { canWake = Boolean(BUILDER), patience = 30_000, repeat = !init.method } = options;
  let response: Response;
  try {
    // A dropped connection leaves requests unanswered. Browsers only notice, and connect again, when they keep being asked.
    const limit = repeat && tries < 5 ? 5000 : patience;
    response = await fetch(url, Number.isFinite(limit) ? { ...init, signal: AbortSignal.timeout(limit) } : init);
  } catch {
    if (repeat && tries < 5) {
      await new Promise((resolve) => setTimeout(resolve, 300 * tries));
      return send<T>(url, init, options, tries + 1);
    }
    throw new RequestError(unreachable());
  }
  const body = await response.json().catch(() => null);
  // These come from the sleeping machine's address, so the builder never saw the request and it is safe to repeat.
  if (body === null && canWake && [410, 502].includes(response.status)) {
    await wake();
    return send<T>(url, init, { ...options, canWake: false });
  }
  // Our own replies are always JSON. Anything else came from something in between.
  if (!response.ok || body === null || typeof body !== "object") {
    throw new RequestError(typeof body?.error === "string" ? body.error : unreachable(), response.status);
  }
  return body as T;
}

/** Read the same self-contained HTML the preview loads, without sending a Gemini key. */
export async function readPage(url: string, signal: AbortSignal): Promise<string> {
  const read = () => fetch(url, { signal, redirect: "error" });
  let response = await read();
  if (BUILDER && [410, 502].includes(response.status)) {
    await wake();
    response = await read();
  }
  if (!response.ok || !response.headers.get("content-type")?.startsWith("text/html")) {
    throw new RequestError("Couldn’t load this version’s code.", response.status);
  }
  return response.text();
}

/** Adds the person's key, only for requests that use Gemini. */
const withKey = (headers: Record<string, string> = {}) => ({ ...headers, "X-Gemini-Key": readKey() ?? "" });

const post = <T>(path: string, body: unknown = {}, headers: Record<string, string> = {}) =>
  request<T>(path, { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body) });

export const listJobs = () => request<JobSummary[]>("");
export const deleteJob = (id: string) => request(`/${id}`, { method: "DELETE" });
export const sendAnswers = (id: string, answers: Record<string, string>) => post<Job>(`/${id}/answers`, { answers }, withKey());
export const askChange = (id: string, instruction: string) => post<Job>(`/${id}/change`, { instruction }, withKey());
export const chooseVersion = (id: string, number: number) => post<Job>(`/${id}/choose`, { number });
export const retryJob = (id: string) => post<Job>(`/${id}/retry`, {}, withKey());
export const stopJob = (id: string) => request<Job>(`/${id}/stop`, { method: "POST" }, { repeat: true });

export const MAX_UPLOAD = 200 * 1024 * 1024;
export const TOO_BIG = "That video is over 200 MB. Try a shorter one.";

export async function createJob(prompt: string, video: File | null) {
  if (video && video.size > MAX_UPLOAD) throw new Error(TOO_BIG);
  const form = new FormData();
  form.append("prompt", prompt);
  if (video) form.append("video", video);
  if (!BUILDER) return request<Job>("", { method: "POST", headers: withKey(), body: form }, { patience: Infinity });
  await wake();
  const { ticket } = await send<{ ticket: string }>("/api/tickets", { method: "POST", body: "{}" }, { repeat: true });
  return send<Job>(`${BUILDER}/api/jobs`, { method: "POST", headers: withKey({ "X-Ticket": ticket }), body: form }, { patience: Infinity });
}

export async function checkKey(key: string) {
  // Header values can only hold plain characters, so catch a wrong paste here.
  if (!/^[\w.-]{20,200}$/.test(key)) throw new Error("That doesn't look like a Gemini key.");
  await send("/api/key", { method: "POST", headers: { "X-Gemini-Key": key } });
}

/** Loads a build, keeps it fresh while work is running, and checks again when the person returns to the tab. */
export function useJob(id: string) {
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);
  // Replies to older requests are dropped, so a slow one can't undo something newer.
  const latest = useRef(0);
  const busy = !missing && (job ? isBusy(job.status) : true);

  const load = useCallback(async () => {
    const ticket = ++latest.current;
    try {
      const next = await request<Job>(`/${id}`);
      if (ticket !== latest.current) return;
      setJob(next);
      setError(null);
    } catch (problem) {
      if (ticket !== latest.current) return;
      setError((problem as Error).message);
      if ((problem as RequestError).status === 404) {
        setMissing(true);
        setJob(null);
      }
    }
  }, [id]);

  useEffect(() => {
    if (!busy) return;
    let active = true;
    let timer: number;
    const poll = async () => {
      await load();
      if (active) timer = window.setTimeout(poll, 1500);
    };
    timer = window.setTimeout(poll, 0);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [busy, load]);

  useEffect(() => {
    if (busy || missing) return;
    const refresh = () => document.visibilityState === "visible" && void load();
    document.addEventListener("visibilitychange", refresh);
    return () => document.removeEventListener("visibilitychange", refresh);
  }, [busy, missing, load]);

  /** Runs an action, then shows the build it returns. */
  const act = useCallback(async (action: Promise<Job>) => {
    const ticket = ++latest.current;
    try {
      const next = await action;
      if (ticket === latest.current) {
        setJob(next);
        setError(null);
      }
      return true;
    } catch (problem) {
      const { status, message } = problem as RequestError;
      // Another tab changed this build, or the reply got lost, so show what it is now along with the message.
      if ([0, 404, 409].includes(status)) await load();
      setError(message);
      return false;
    }
  }, [load]);

  return { job, error, act };
}
