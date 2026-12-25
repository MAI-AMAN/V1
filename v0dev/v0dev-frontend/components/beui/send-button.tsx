"use client";

// Adapted from beUI's Prompt Input (beui.dev/components/agents/prompt-input), MIT, see LICENSE.txt.
// The same look and motion, in CSS rather than an animation library.

import { ArrowUpIcon, StopIcon } from "@phosphor-icons/react";

import { Hint } from "@/components/hint";
import { cn } from "@/lib/utils";

interface SendButtonProps {
  ready: boolean;
  /** Shows a thin arc circling the button. */
  working: boolean;
  /** Turns send into stop. */
  onStop?: () => void;
  className?: string;
}

const face = "col-start-1 row-start-1 transition-[opacity,scale,filter,translate] duration-200 ease-out motion-reduce:transition-none";

export function SendButton({ ready, working, onStop, className }: SendButtonProps) {
  const label = onStop ? "Stop" : "Send";
  return (
    <span className="relative flex">
      <Hint text={label}>
        <button
          type={onStop ? "button" : "submit"}
          aria-label={label}
          disabled={!onStop && (!ready || working)}
          onClick={(event) => {
            if (!onStop) return;
            // The button may turn back into send during this click, which must not send anything.
            event.preventDefault();
            onStop();
          }}
          className={cn(
            "grid place-items-center rounded-full outline-none transition-[background-color,color,scale] duration-200 active:scale-95 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-raised disabled:cursor-default disabled:active:scale-100 motion-reduce:transition-none",
            onStop
              ? "bg-foreground text-primary-foreground hover:bg-white"
              : "bg-brand text-white hover:bg-[#5593f7] disabled:bg-input disabled:text-muted-foreground",
            className,
          )}
        >
          {/* A little blur melts the arrow into the square, so it reads as one icon changing. */}
          <ArrowUpIcon size={17} weight="bold" className={cn(face, onStop && "-translate-y-[3px] scale-75 opacity-0 blur-[2px]")} />
          <StopIcon size={14} weight="fill" className={cn(face, !onStop && "translate-y-[3px] scale-75 opacity-0 blur-[2px]")} />
        </button>
      </Hint>
      {working ? (
        <svg aria-hidden="true" viewBox="0 0 40 40" fill="none" strokeWidth="1.5" className="pointer-events-none absolute -inset-1 animate-spin motion-reduce:animate-none">
          <circle cx="20" cy="20" r="19" stroke="currentColor" strokeOpacity="0.15" />
          <circle cx="20" cy="20" r="19" stroke="currentColor" strokeLinecap="round" strokeDasharray="30 90" />
        </svg>
      ) : null}
    </span>
  );
}
