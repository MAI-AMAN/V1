import { CheckIcon, CodeIcon, CopyIcon } from "@phosphor-icons/react";
import { memo, type RefObject, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { readPage } from "@/lib/api";

type Source = { full: string; compact: string };

export function CodeView({ src }: { src: string }) {
  const [source, setSource] = useState<Source | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 90_000);
    let active = true;
    readPage(src, controller.signal).then((full) => {
      if (!active) return;
      // Keep embedded files intact for copying. A single photograph can span millions of characters.
      const compact = full.replace(/(data:(?:image|font)\/[\w.+-]+;base64,)[a-z0-9+/=]{128,}/gi, "$1…");
      setSource({ full, compact });
    }).catch(() => {
      if (active) setFailed(true);
    }).finally(() => window.clearTimeout(timeout));
    return () => {
      active = false;
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [src, attempt]);

  if (source) return <SourcePanel source={source} />;
  return (
    <div className="grid h-full place-content-center justify-items-center gap-3 bg-background">
      {failed ? (
        <>
          <p role="alert">Couldn’t load this version’s code.</p>
          <Button variant="secondary" onClick={() => { setFailed(false); setAttempt(attempt + 1); }}>Try again</Button>
        </>
      ) : <Spinner aria-label="Loading code" size={20} />}
    </div>
  );
}

function SourcePanel({ source }: { source: Source }) {
  const [expanded, setExpanded] = useState(false);
  const [copied, setCopied] = useState(false);
  const [manual, setManual] = useState(0);
  const code = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 2000);
    return () => window.clearTimeout(timer);
  }, [copied]);
  useEffect(() => {
    if (manual && code.current) window.getSelection()?.selectAllChildren(code.current);
  }, [manual]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(source.full);
      setManual(0);
      setCopied(true);
    } catch {
      setExpanded(true);
      setCopied(false);
      setManual((attempt) => attempt + 1);
    }
  }

  const text = expanded ? source.full : source.compact;
  return (
    <section aria-label="Generated code" className="flex h-full min-w-0 flex-col bg-background">
      <div className="flex min-h-10 flex-wrap items-center gap-1 border-y border-border px-2 py-1">
        <span className="mr-auto flex items-center gap-2 px-1 font-mono text-xs text-muted-foreground">
          <CodeIcon className="text-ring max-sm:hidden" size={16} />index.html
        </span>
        {source.full !== source.compact ? (
          <Button variant="ghost" size="sm" className="px-2 text-xs text-muted-foreground" aria-pressed={expanded}
            onClick={() => { setManual(0); setExpanded(!expanded); }}>
            {expanded ? "Fold assets" : "Show assets"}
          </Button>
        ) : null}
        <Button variant="secondary" size="sm" className="px-2 text-xs" onClick={copy} aria-live="polite">
          {copied ? <CheckIcon className="text-green-400" /> : <CopyIcon />}
          {copied ? "Copied" : "Copy code"}
        </Button>
      </div>
      {manual ? <p role="status" className="px-3 py-2 text-sm">Clipboard access blocked. Use your device’s Copy command on the selected code.</p> : null}
      <div tabIndex={0} role="region" aria-label="Source code" className="scroll-thin flex min-h-0 flex-1 overflow-auto font-mono text-[13px] leading-6 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset">
        <SourceLines text={text} codeRef={code} />
      </div>
    </section>
  );
}

// Render untrusted HTML only as text. Keep the gutter outside the selectable source.
const SourceLines = memo(function SourceLines({ text, codeRef }: { text: string; codeRef: RefObject<HTMLElement | null> }) {
  const count = (text.match(/\n/g)?.length ?? 0) + 1;
  return (
    <>
      <pre aria-hidden className="sticky left-0 h-fit shrink-0 border-r border-border bg-background px-3 py-3 text-right text-muted-foreground select-none">
        {count <= 20000 ? Array.from({ length: count }, (_, i) => i + 1).join("\n") : null}
      </pre>
      <pre className="h-fit shrink-0 p-3 text-zinc-200 [tab-size:2]"><code ref={codeRef}>{highlight(text)}</code></pre>
    </>
  );
});

/** Light accents for tags, quoted values and CSS properties. Skip tokenizing large raw files. */
function highlight(text: string) {
  if (text.length > 250_000) return text;
  const parts = text.split(/(<\/?[\w!-]+|"[^"\n]*"|'[^'\n]*'|^[ \t]*[\w-]+(?=\s*:))/gm);
  if (parts.length > 30000) return text;
  return parts.map((part, i) => {
    if (i % 2 === 0) return part;
    const color = part.startsWith("<") ? "text-sky-300" : /^["']/.test(part) ? "text-emerald-300" : "text-violet-300";
    return <span key={i} className={color}>{part}</span>;
  });
}
