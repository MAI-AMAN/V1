"use client";

import { ArrowUpIcon, PlusIcon, StopIcon, VideoCameraIcon, XIcon } from "@phosphor-icons/react";
import { useRef } from "react";

import { Hint } from "@/components/hint";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  placeholder: string;
  label: string;
  canSend: boolean;
  sending?: boolean;
  disabled?: boolean;
  compact?: boolean;
  /** Replaces the send button while something is running. */
  onStop?: () => void;
  video?: { file: File; url: string } | null;
  onVideo?: (file: File | null) => void;
  recorder?: { seconds: number | null; start: () => void; stop: () => void };
}

const clock = (seconds: number) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

export function Composer(props: ComposerProps) {
  const { value, canSend, sending, disabled, compact, video, onVideo, recorder } = props;
  const input = useRef<HTMLInputElement>(null);
  const seconds = recorder?.seconds ?? null;

  return (
    <form
      className={cn("bg-raised", compact ? "rounded-2xl p-2" : "rounded-3xl p-3")}
      onSubmit={(event) => {
        event.preventDefault();
        if (canSend && !sending) props.onSend();
      }}
    >
      {video ? (
        <div className="relative mb-2 w-44">
          <video src={video.url} muted playsInline preload="metadata" className="aspect-video w-full rounded-xl bg-black object-cover" />
          <button
            type="button"
            aria-label="Remove recording"
            disabled={disabled}
            onClick={() => onVideo?.(null)}
            className="absolute top-1.5 right-1.5 grid size-6 place-items-center rounded-full bg-black/70 text-white outline-none hover:bg-black focus-visible:ring-2 focus-visible:ring-ring"
          >
            <XIcon size={12} weight="bold" />
          </button>
        </div>
      ) : null}

      <textarea
        aria-label={props.label}
        value={value}
        disabled={disabled}
        maxLength={compact ? 2000 : 5000}
        placeholder={props.placeholder}
        onChange={(event) => props.onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            event.currentTarget.form?.requestSubmit();
          }
        }}
        className={cn(
          "scroll-thin field-sizing-content block max-h-52 w-full resize-none bg-transparent px-2 outline-none placeholder:text-muted-foreground disabled:opacity-60",
          compact ? "min-h-9 py-1.5" : "min-h-12 py-1.5 text-base",
        )}
      />

      <div className="flex items-center gap-1 pt-1">
        {recorder && seconds !== null ? (
          <>
            <span className="flex items-center gap-2 px-2 text-sm tabular-nums" role="status">
              <span className="size-2 animate-pulse rounded-full bg-destructive" />
              {clock(seconds)}
              <span className="text-muted-foreground">Scroll slowly from top to bottom</span>
            </span>
            <Button type="button" className="ml-auto rounded-full" onClick={recorder.stop}>
              Stop recording
            </Button>
          </>
        ) : (
          <>
            {onVideo && recorder ? (
              <>
                <input
                  ref={input}
                  type="file"
                  accept="video/*"
                  className="hidden"
                  onChange={(event) => {
                    onVideo(event.target.files?.[0] ?? null);
                    event.target.value = "";
                  }}
                />
                <Hint text="Upload a recording">
                  <Button type="button" variant="ghost" size="icon" className="rounded-full" aria-label="Upload a recording" disabled={disabled} onClick={() => input.current?.click()}>
                    <PlusIcon />
                  </Button>
                </Hint>
                <Hint text="Record a website">
                  <Button type="button" variant="ghost" size="icon" className="rounded-full" aria-label="Record a website" disabled={disabled} onClick={recorder.start}>
                    <VideoCameraIcon />
                  </Button>
                </Hint>
              </>
            ) : null}
            {props.onStop ? (
              <Hint text="Stop">
                <Button type="button" size="icon" variant="secondary" className="ml-auto rounded-full" aria-label="Stop" onClick={props.onStop}>
                  <StopIcon weight="fill" />
                </Button>
              </Hint>
            ) : (
              <button
                type="submit"
                aria-label="Send"
                disabled={!canSend || sending}
                className="ml-auto grid size-8 place-items-center rounded-full bg-brand text-white outline-none transition-colors hover:bg-[#5593f7] focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-raised disabled:cursor-default disabled:bg-input disabled:text-muted-foreground"
              >
                <ArrowUpIcon size={16} weight="bold" />
              </button>
            )}
          </>
        )}
      </div>
    </form>
  );
}
