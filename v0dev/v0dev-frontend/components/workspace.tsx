"use client";

import { ArrowLeftIcon, ArrowSquareOutIcon, CodeIcon, DesktopIcon, DeviceMobileIcon, DownloadSimpleIcon } from "@phosphor-icons/react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { CodeView } from "@/components/code-view";
import { PageCompare } from "@/components/compare/page-compare";
import { Composer } from "@/components/composer";
import { Hint } from "@/components/hint";
import { useKey } from "@/components/key-dialog";
import { Questions } from "@/components/questions";
import { LatticeLoader } from "@/components/react-bits/LatticeLoader";
import ShinyText from "@/components/react-bits/ShinyText";
import { Button } from "@/components/ui/button";
import { SegmentedControl, SegmentedControlItem } from "@/components/ui/segmented-control";
import { Spinner } from "@/components/ui/spinner";
import { askChange, chooseVersion, imageUrl, isBusy, type Job, type Live, liveUrl, pageUrl, retryJob, sendAnswers, stopJob, useJob, type Version } from "@/lib/api";
import { useSize } from "@/lib/use-size";
import { cn } from "@/lib/utils";

type View = "Site" | "Code" | "Compare";
type Device = "desktop" | "phone";

export function Workspace({ id }: { id: string }) {
  const { job, error, act } = useJob(id);
  const { askForKey, ensureKey } = useKey();
  const [view, setView] = useState<View>("Site");
  const [device, setDevice] = useState<Device>("desktop");
  const [picked, setPicked] = useState<number | null>(null);
  const [change, setChange] = useState("");
  const [sending, setSending] = useState(false);
  const locked = useRef(false);

  if (!job) {
    return (
      <main className="grid min-h-dvh place-items-center">
        {error ? (
          <div className="space-y-4 text-center">
            <p>{error}</p>
            <Button variant="secondary" render={<Link href="/" />}>Back home</Button>
          </div>
        ) : (
          <Spinner size={20} className="text-muted-foreground" />
        )}
      </main>
    );
  }

  const busy = isBusy(job.status);
  // While work is running, follow the newest best version unless the person picked one.
  const shown = picked !== null && picked < job.versions.length ? picked : job.current;
  const activeView = view === "Compare" && !job.reference ? "Site" : view;

  const pick = (number: number) => {
    setPicked(number);
    if (!busy) void act(chooseVersion(id, number));
  };

  /** Runs something that uses Gemini, asking for a key first if there isn't one. */
  const run = async (action: () => Promise<Job>) => {
    if (locked.current) return false;
    locked.current = true;
    try {
      if (!(await ensureKey())) return false;
      setSending(true);
      const ok = await act(action());
      if (ok) setPicked(null);
      return ok;
    } finally {
      setSending(false);
      locked.current = false;
    }
  };

  return (
    <main className="flex h-dvh flex-col-reverse gap-2 p-2 lg:flex-row">
      <aside className="flex max-h-[46dvh] shrink-0 flex-col lg:max-h-none lg:w-[340px]">
        <header className="hidden h-12 items-center gap-1 pr-2 lg:flex">
          <Hint text="All websites" side="bottom">
            <Button variant="ghost" size="icon" className="rounded-full" aria-label="All websites" render={<Link href="/" />}>
              <ArrowLeftIcon />
            </Button>
          </Hint>
          <h1 className="truncate font-medium">{job.title}</h1>
        </header>
        <History job={job} shown={shown} busy={busy} onPick={pick} sending={sending} onChangeKey={() => void askForKey()} onRetry={() => run(() => retryJob(id))} />
        {error ? <p role="alert" className="px-3 pb-2 text-danger">{error}</p> : null}
        {job.status === "done" || busy ? (
          <Composer
            compact
            value={change}
            onChange={setChange}
            label="Ask for a change"
            placeholder={busy ? "You can ask for changes when this is ready" : "Ask for a change"}
            disabled={busy}
            canSend={Boolean(change.trim())}
            sending={sending}
            onSend={async () => {
              if (await run(async () => {
                // The change applies to the version on screen, even if it was picked while building.
                if (shown !== null && shown !== job.current) await chooseVersion(id, shown);
                return askChange(id, change);
              })) setChange("");
            }}
            onStop={busy ? () => void act(stopJob(id)) : undefined}
          />
        ) : null}
      </aside>

      <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-2xl bg-panel">
        <div className="flex h-12 shrink-0 items-center gap-2 px-2 max-sm:gap-1 max-sm:px-1">
          <Button variant="ghost" size="icon" className="rounded-full lg:hidden" aria-label="All websites" render={<Link href="/" />}>
            <ArrowLeftIcon />
          </Button>
          {shown !== null ? (
            <>
              <SegmentedControl aria-label="View" role="group" className="shrink-0">
                {(["Site", "Code", "Compare"] as const).map((item) => (
                  item === "Compare" && !job.reference ? null : (
                    <SegmentedControlItem
                      key={item}
                      className="max-sm:px-1.5 max-sm:text-sm"
                      aria-pressed={activeView === item}
                      data-pressed={activeView === item ? "" : undefined}
                      onClick={() => setView(item)}
                    >
                      {item === "Code" ? <CodeIcon className="max-sm:hidden" /> : null}
                      {item}
                    </SegmentedControlItem>
                  )
                ))}
              </SegmentedControl>
              {activeView === "Site" ? (
                <div role="group" aria-label="Screen size" className="flex gap-0.5">
                  {([["desktop", "Desktop", DesktopIcon], ["phone", "Phone", DeviceMobileIcon]] as const).map(([key, name, Icon]) => (
                    <Hint key={key} text={name} side="bottom">
                      <Button variant="ghost" size="icon" aria-label={name} aria-pressed={device === key} className={cn(device === key && "max-[375px]:hidden", device === key ? "bg-input" : "text-muted-foreground")} onClick={() => setDevice(key)}>
                        <Icon />
                      </Button>
                    </Hint>
                  ))}
                </div>
              ) : null}
              <div className="ml-auto flex items-center gap-1">
                <Hint text="Open in a new tab" side="bottom">
                  <Button variant="ghost" size="icon" aria-label="Open in a new tab" className="max-sm:hidden" render={<a href={pageUrl(id, shown)} target="_blank" rel="noreferrer" />}>
                    <ArrowSquareOutIcon />
                  </Button>
                </Hint>
                <Button aria-label="Download" className="max-sm:w-9 max-sm:px-0" render={<a href={`/api/jobs/${id}/download?version=${shown}`} download />}>
                  <DownloadSimpleIcon />
                  <span className="max-sm:hidden">Download</span>
                </Button>
              </div>
            </>
          ) : null}
        </div>
        <div className="relative min-h-0 flex-1">
          {job.status === "asking" ? (
            <Questions questions={job.questions} sending={sending} onSend={(answers) => run(() => sendAnswers(id, answers))} />
          ) : shown === null ? (
            <Waiting job={job} busy={busy} sending={sending} onChangeKey={() => void askForKey()} onRetry={() => run(() => retryJob(id))} />
          ) : activeView === "Compare" ? (
            <PageCompare before={imageUrl(id, "reference")} after={imageUrl(id, `v${shown}`)} />
          ) : (
            <VersionPane key={pageUrl(id, shown)} src={pageUrl(id, shown)} device={device} title={job.title} code={activeView === "Code"} />
          )}
        </div>
      </section>
    </main>
  );
}

function History({ job, shown, busy, sending, onPick, onChangeKey, onRetry }: { job: Job; shown: number | null; busy: boolean; sending: boolean; onPick: (number: number) => void; onChangeKey: () => void; onRetry: () => void }) {
  return (
    <div className="scroll-thin min-h-0 flex-1 overflow-y-auto px-1 py-2">
      {job.prompt ? <p className="mb-4 ml-8 w-fit max-w-full rounded-2xl bg-raised px-3.5 py-2 break-words justify-self-end">{job.prompt}</p> : null}
      <ul className="space-y-0.5">
        {job.versions.map((version) => (
          <li key={version.number}>
            <VersionRow version={version} selected={version.number === shown} onPick={() => onPick(version.number)} />
          </li>
        ))}
      </ul>
      {busy ? (
        <p role="status" className="flex h-9 items-center gap-2.5 px-3 text-muted-foreground">
          <LatticeLoader className="text-ring" />
          <ShinyText color="#9a9a9a" shineColor="#f2f2f2" speed={1.8} delay={0.6} className="min-w-0 truncate">
            {job.task === "change" && job.step === "Making your change" ? job.instruction : job.step || "Starting"}
          </ShinyText>
          <Clock key={job.step} />
        </p>
      ) : null}
      {job.error && job.status !== "failed" ? (
        <div role="alert" className="mt-2 rounded-xl bg-muted px-3.5 py-3">
          <p>{job.error}</p>
          <p className="mt-1 text-muted-foreground">Your finished versions are safe.</p>
          {job.task === "change" && job.instruction ? <p className="mt-1 break-words text-muted-foreground">Not made yet: {job.instruction}</p> : null}
          <div className="mt-3 flex gap-2">
            {job.problem ? <Button variant="secondary" onClick={onChangeKey}>Change key</Button> : null}
            <Button variant="secondary" loading={sending} onClick={onRetry}>{job.task === "video" ? "Continue" : "Try again"}</Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** Shows how long a step has taken once it gets long, so a slow one doesn't look stuck. */
function Clock() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, []);
  if (seconds < 10) return null;
  return (
    <span aria-hidden className="ml-auto shrink-0 tabular-nums">
      {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}
    </span>
  );
}

function VersionRow({ version, selected, onPick }: { version: Version; selected: boolean; onPick: () => void }) {
  const row = (
    <button
      type="button"
      aria-pressed={selected}
      aria-label={`Version ${version.number + 1}, ${version.label}${version.score === null ? "" : `, ${Math.round(version.score)}% match`}`}
      onClick={onPick}
      className={cn(
        "flex h-9 w-full items-center justify-between gap-3 rounded-lg px-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring",
        selected ? "bg-input" : "text-muted-foreground hover:bg-accent hover:text-foreground",
      )}
    >
      <span className="truncate">{version.label}</span>
      {version.score !== null ? <span className="shrink-0 tabular-nums">{Math.round(version.score)}% match</span> : null}
    </button>
  );
  if (!version.parts) return row;
  const { structure, colour, length } = version.parts;
  return (
    <Hint side="right" text={`Layout ${Math.round(structure)}%, colour ${Math.round(colour)}%, page length ${Math.round(length)}%`}>
      {row}
    </Hint>
  );
}

/** Shows the page while it is written, the recording being worked on, a problem, or a quiet spinner. */
function Waiting({ job, busy, sending, onRetry, onChangeKey }: { job: Job; busy: boolean; sending: boolean; onRetry: () => void; onChangeKey: () => void }) {
  if (job.status === "failed") {
    return (
      <div role="alert" className="grid h-full place-content-center justify-items-center gap-4 px-6 text-center">
        <p className="text-base">{job.error}</p>
        <div className="flex gap-2">
          {job.problem ? <Button variant="secondary" onClick={onChangeKey}>Change key</Button> : null}
          <Button variant="secondary" loading={sending} onClick={onRetry}>Try again</Button>
        </div>
      </div>
    );
  }
  if (job.reference) return <Recording id={job.id} title={job.title} busy={busy} live={job.live ?? null} />;
  if (job.live?.started) return <LivePreview key={job.live.id} id={job.id} title={job.title} live={job.live} />;
  return busy ? (
    <div className="grid h-full place-items-center">
      <LatticeLoader cell={7} className="text-ring" />
    </div>
  ) : null;
}

/**
 * Loads the page being written again if its connection is cut early, as some hosts do after two minutes.
 * The builder then sends everything written so far, and carries on.
 */
function useLiveSource(id: string, live: Live | null | undefined) {
  const [again, setAgain] = useState(0);
  const latest = useRef(live);
  useEffect(() => {
    latest.current = live;
  }, [live]);
  const onLoad = useCallback(() => {
    const ended = latest.current?.id;
    // The news that the page is finished can arrive a little after the page itself.
    window.setTimeout(() => {
      const now = latest.current;
      if (now && now.id === ended && !now.finished) setAgain((count) => count + 1);
    }, 4000);
  }, []);
  return { src: live ? `${liveUrl(id, live.id)}${again ? `?again=${again}` : ""}` : "", onLoad };
}

/** The recording, dimmed, with the new page appearing over it one section at a time. */
function Recording({ id, title, busy, live }: { id: string; title: string; busy: boolean; live: Live | null }) {
  const scroller = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const [page, size] = useSize<HTMLDivElement>();
  const scale = size.width / 1280;
  const writing = live?.started && scale > 0 ? live : null;
  const top = writing ? writing.top * scale : null;
  const source = useLiveSource(id, writing);

  // Keep the section being written in view, until the person scrolls somewhere themselves.
  useEffect(() => {
    const box = scroller.current;
    if (!box || top === null || !following.current) return;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    box.scrollTo({ top: Math.max(0, top - box.clientHeight * 0.15), behavior: still ? "auto" : "smooth" });
  }, [top]);

  const stopFollowing = () => {
    following.current = false;
  };

  return (
    <div className="relative h-full overflow-hidden">
      <div
        ref={scroller}
        role="region"
        aria-label="Your website being built"
        tabIndex={0}
        className="scroll-thin h-full overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
        onWheel={stopFollowing}
        onTouchMove={stopFollowing}
        onPointerDown={stopFollowing}
        onKeyDown={stopFollowing}
      >
        <div ref={page} className="relative">
          {/* eslint-disable-next-line @next/next/no-img-element -- served by the local API */}
          <img src={imageUrl(id, "reference")} alt="The website in your recording" className={cn("w-full", busy && "opacity-45")} />
          {writing ? (
            <div className="absolute inset-x-0 top-0 overflow-hidden transition-[height] duration-700 ease-out motion-reduce:transition-none" style={{ height: writing.bottom * scale }}>
              <iframe
                key={writing.id}
                title={`${title}, being written`}
                src={source.src}
                onLoad={source.onLoad}
                sandbox=""
                tabIndex={-1}
                className="pointer-events-none origin-top-left bg-white"
                style={{ width: 1280, height: writing.height, transform: `scale(${scale})` }}
              />
            </div>
          ) : null}
        </div>
      </div>
      {busy && !writing ? <div aria-hidden className="reading-sweep pointer-events-none absolute inset-x-0 top-0 h-1/3 motion-reduce:hidden" /> : null}
    </div>
  );
}

function LivePreview({ id, title, live }: { id: string; title: string; live: Live }) {
  const { src, onLoad } = useLiveSource(id, live);
  return <Preview src={src} device="desktop" title={title} onLoad={onLoad} />;
}

/** Keep a visited preview mounted so reading the code preserves the site's scroll position. */
function VersionPane({ src, device, title, code }: { src: string; device: Device; title: string; code: boolean }) {
  const [visited, setVisited] = useState({ site: !code, code });
  if (code && !visited.code) setVisited({ ...visited, code: true });
  if (!code && !visited.site) setVisited({ ...visited, site: true });

  return (
    <>
      {visited.site ? (
        <div className={cn("absolute inset-0", code && "invisible")} inert={code}>
          <Preview src={src} device={device} title={title} />
        </div>
      ) : null}
      {visited.code ? (
        <div hidden={!code} className="h-full">
          <CodeView src={src} />
        </div>
      ) : null}
    </>
  );
}

function Preview({ src, device, title, onLoad }: { src: string; device: Device; title: string; onLoad?: () => void }) {
  const [ref, size] = useSize<HTMLDivElement>();
  const phone = device === "phone";
  // Desktop pages are drawn at full width and scaled to fit, so the layout is the real one.
  const width = phone ? 390 : Math.max(1280, size.width);
  const scale = phone ? Math.min(1, size.width / width) : size.width / width;
  const height = phone ? size.height - 24 : size.height / (scale || 1);

  return (
    <div ref={ref} className="h-full overflow-hidden">
      {size.width > 0 ? (
        <iframe
          title={`Preview of ${title}`}
          src={src}
          sandbox=""
          onLoad={onLoad}
          className={cn("origin-top-left bg-white", phone && "mx-auto rounded-2xl")}
          style={{ width, height, transform: scale === 1 ? undefined : `scale(${scale})` }}
        />
      ) : null}
    </div>
  );
}
