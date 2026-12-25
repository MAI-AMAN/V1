"use client";

import { XIcon } from "@phosphor-icons/react";
import { useRef } from "react";

import { SendButton } from "@/components/beui/send-button";
import { Hint } from "@/components/hint";
import { AddIcon, RecordIcon } from "@/components/icons";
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

/** The round buttons for adding a recording. */
const tool = "size-9 rounded-full border-0 bg-muted hover:bg-input sm:size-9";

const clock = (seconds: number) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

export function Composer(props: ComposerProps) {
  const { value, canSend, sending, disabled, compact, video, onVideo, recorder } = props;
  const input = useRef<HTMLInputElement>(null);
  const seconds = recorder?.seconds ?? null;

  return (
    <form
      className={cn("bg-raised transition-colors focus-within:bg-[#252525]", compact ? "rounded-2xl p-2" : "rounded-[28px] p-3")}
      onSubmit={(event) => {
        event.preventDefault();
        if (canSend && !sending) props.onSend();
      }}
    >
      {video ? (
        <div className="appear relative mb-2 w-44">
          <video src={video.url} muted playsInline preload="metadata" className="aspect-video w-full rounded-2xl bg-black object-cover" />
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

      {/* The hidden copy of the text sets the height, so the box grows with it in every browser. */}
      <div className={cn("relative", !compact && "text-base")}>
        <div aria-hidden="true" className={cn("invisible max-h-52 overflow-hidden px-2 py-1.5 break-words whitespace-pre-wrap", compact ? "min-h-9" : "min-h-14")}>
          {`${value || props.placeholder}\u200b`}
        </div>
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
          className="scroll-thin absolute inset-0 size-full resize-none bg-transparent px-2 py-1.5 outline-none placeholder:text-muted-foreground disabled:opacity-60"
        />
      </div>

      <div className={cn("flex items-center gap-1.5 pt-1", !compact && "min-h-10")}>
        {recorder && seconds !== null ? (
          <>
            <span className="flex items-center gap-2 px-2 text-sm tabular-nums" role="status">
              <span className="size-2 rounded-full bg-destructive" />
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
                  <Button type="button" variant="ghost" size="icon" className={tool} aria-label="Upload a recording" disabled={disabled} onClick={() => input.current?.click()}>
                    <AddIcon className="size-[22px] opacity-100" />
                  </Button>
                </Hint>
                <Hint text="Record a website">
                  <Button type="button" variant="ghost" size="icon" className={cn(tool, "group/record")} aria-label="Record a website" disabled={disabled} onClick={recorder.start}>
                    <RecordIcon className="size-[22px] opacity-100" />
                  </Button>
                </Hint>
              </>
            ) : null}
            <span className="ml-auto">
              <SendButton ready={canSend} working={Boolean(sending || props.onStop)} onStop={props.onStop} className={compact ? "size-8" : "size-9"} />
            </span>
          </>
        )}
      </div>
    </form>
  );
}
