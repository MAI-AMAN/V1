"use client";

import { KeyIcon, TrashIcon } from "@phosphor-icons/react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { Composer } from "@/components/composer";
import { useKey } from "@/components/key-dialog";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { createJob, deleteJob, imageUrl, isBusy, type JobSummary, listJobs, MAX_UPLOAD, TOO_BIG } from "@/lib/api";
import { useRecorder } from "@/lib/use-recorder";

export default function HomePage() {
  const router = useRouter();
  const { askForKey, ensureKey } = useKey();
  const [prompt, setPrompt] = useState("");
  const [video, setVideo] = useState<{ file: File; url: string } | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Null until the list has loaded.
  const [jobs, setJobs] = useState<JobSummary[] | null>(null);
  const [offline, setOffline] = useState<string | null>(null);
  // A second click can arrive before the screen updates, so this is checked at once.
  const locked = useRef(false);
  const gone = useRef(false);

  const attach = useCallback((file: File | null) => {
    setError(null);
    if (file && !file.type.startsWith("video/")) {
      setError("Add a video file, such as an MP4, MOV or WebM.");
      return;
    }
    if (file && file.size > MAX_UPLOAD) {
      setError(TOO_BIG);
      return;
    }
    if (file && !file.size) {
      setError("That video is empty. Try another one.");
      return;
    }
    setVideo((previous) => {
      if (previous) URL.revokeObjectURL(previous.url);
      return file ? { file, url: URL.createObjectURL(file) } : null;
    });
  }, []);
  const recorder = useRecorder(attach, setError);

  useEffect(() => {
    listJobs().then(setJobs, (problem: Error) => setOffline(problem.message));
  }, []);

  const working = sending || recorder.recording || video !== null;
  useEffect(() => {
    gone.current = false;
    return () => {
      gone.current = true;
    };
  }, []);
  useEffect(() => {
    if (!working) return;
    // An unsent recording exists only in this tab, so check before closing it.
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [working]);

  const send = async () => {
    if (locked.current) return;
    locked.current = true;
    if (!(await ensureKey())) {
      locked.current = false;
      return;
    }
    setSending(true);
    setError(null);
    setOffline(null);
    try {
      const job = await createJob(prompt, video?.file ?? null);
      if (!gone.current) router.push(`/build/${job.id}`);
    } catch (problem) {
      setError((problem as Error).message);
      setSending(false);
      locked.current = false;
    }
  };

  const remove = async (id: string) => {
    try {
      await deleteJob(id);
      setJobs((list) => list?.filter((job) => job.id !== id) ?? null);
    } catch (problem) {
      setError((problem as Error).message);
    }
  };

  return (
    <main
      className="flex min-h-dvh flex-col px-6"
      onDragOver={(event) => event.preventDefault()}
      onDrop={(event) => {
        event.preventDefault();
        const { files } = event.dataTransfer;
        if (sending || recorder.recording || !files.length) return;
        if (files.length > 1) setError("Add one video at a time.");
        else attach(files[0]);
      }}
    >
      <header className="flex h-14 items-center justify-between">
        <span className="text-[17px] font-semibold tracking-tight">v0dev</span>
        <Button variant="ghost" className="-mr-3" onClick={() => void askForKey()}>
          <KeyIcon />
          Gemini key
        </Button>
      </header>

      <section className="mx-auto w-full max-w-[680px] pt-[clamp(48px,15vh,150px)]">
        <h1 className="mb-7 text-center text-[32px] leading-tight font-medium tracking-[-0.025em] text-balance">
          Show me a site you like
        </h1>
        <Composer
          value={prompt}
          onChange={setPrompt}
          onSend={send}
          label="Describe your website"
          placeholder={video ? "Anything to change? Leave empty for a close match" : "Record a website, or describe one"}
          canSend={Boolean(prompt.trim() || video)}
          sending={sending}
          disabled={sending}
          video={video}
          onVideo={attach}
          recorder={recorder}
        />
        {error ? (
          <p role="alert" className="mt-3 px-3 text-danger">{error}</p>
        ) : offline && !sending ? (
          <p role="status" className="mt-3 px-3 text-muted-foreground">{offline}</p>
        ) : null}
        {sending ? <p role="status" className="mt-3 px-3 text-muted-foreground">{video ? "Preparing your recording" : "Starting"}</p> : null}
      </section>

      {jobs?.length === 0 || offline ? <ExampleCard /> : null}

      {jobs && jobs.length > 0 ? (
        <section aria-label="Your websites" className="mx-auto mt-20 grid w-full max-w-[1040px] grid-cols-1 gap-x-5 gap-y-7 pb-16 sm:grid-cols-2 lg:grid-cols-3">
          {jobs.map((job) => (
            <JobCard key={job.id} job={job} onDelete={() => remove(job.id)} />
          ))}
        </section>
      ) : null}
    </main>
  );
}

/** A finished rebuild to look at, for anyone who hasn't made one yet. */
function ExampleCard() {
  return (
    <Link href="/example" className="group mx-auto mt-14 mb-16 block w-full max-w-[440px] rounded-2xl outline-none focus-visible:ring-2 focus-visible:ring-ring">
      <span className="grid aspect-[16/10] grid-cols-2 gap-0.5 overflow-hidden rounded-2xl bg-background">
        {["original", "rebuilt"].map((side) => (
          <span key={side} className="overflow-hidden bg-panel">
            {/* eslint-disable-next-line @next/next/no-img-element -- a fixed local picture */}
            <img src={`/example/${side}.jpg`} alt="" className={`h-full w-[200%] max-w-none object-cover object-top transition-opacity group-hover:opacity-85 ${side === "rebuilt" ? "-translate-x-1/2" : ""}`} />
          </span>
        ))}
      </span>
      <span className="flex h-8 items-end justify-between gap-3 px-1">
        <span className="font-medium">See a rebuilt page</span>
        <span className="text-muted-foreground tabular-nums">90% match</span>
      </span>
    </Link>
  );
}

function JobCard({ job, onDelete }: { job: JobSummary; onDelete: () => void }) {
  const [confirming, setConfirming] = useState(false);
  const status = isBusy(job.status) ? "Building" : job.status === "asking" ? "Has questions for you" : job.status === "failed" ? "Didn't finish" : null;

  return (
    <article className="group relative" onMouseLeave={() => setConfirming(false)}>
      <Link href={`/build/${job.id}`} className="block rounded-2xl outline-none focus-visible:ring-2 focus-visible:ring-ring">
        <div className="grid aspect-[16/10] place-items-center overflow-hidden rounded-2xl bg-panel text-muted-foreground">
          {job.current !== null ? (
            // eslint-disable-next-line @next/next/no-img-element -- served by the local API
            <img src={imageUrl(job.id, `v${job.current}`)} alt="" className="size-full object-cover object-top transition-opacity group-hover:opacity-85" />
          ) : isBusy(job.status) ? (
            <Spinner size={20} />
          ) : (
            status
          )}
        </div>
        <div className="flex h-8 items-end justify-between gap-3 px-1">
          <span className="truncate font-medium">{job.title}</span>
          {status && job.current !== null ? <span className="shrink-0 text-muted-foreground">{status}</span> : null}
        </div>
      </Link>
      {isBusy(job.status) ? null : (
        <button
          type="button"
          aria-label={confirming ? `Confirm deleting ${job.title}` : `Delete ${job.title}`}
          onClick={() => (confirming ? onDelete() : setConfirming(true))}
          onBlur={() => setConfirming(false)}
          className="absolute top-2.5 right-2.5 flex h-8 min-w-8 items-center justify-center rounded-full bg-black/75 px-2 text-white opacity-0 outline-none transition-opacity group-hover:opacity-100 focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:opacity-100"
        >
          {confirming ? <span className="px-1.5">Delete</span> : <TrashIcon size={16} />}
        </button>
      )}
    </article>
  );
}
