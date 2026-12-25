"use client";

import { Dialog as DialogPrimitive } from "@base-ui/react/dialog";
import { XIcon } from "@phosphor-icons/react";
import type React from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/* From the Coss UI dialog, trimmed to what v0dev uses. */
export const Dialog: typeof DialogPrimitive.Root = DialogPrimitive.Root;

export function DialogPopup({ className, children, ...props }: DialogPrimitive.Popup.Props): React.ReactElement {
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Backdrop className="fixed inset-0 z-50 bg-black/60 transition-opacity duration-200 data-ending-style:opacity-0 data-starting-style:opacity-0" />
      <DialogPrimitive.Viewport className="fixed inset-0 z-50 grid grid-rows-[1fr_auto_3fr] justify-items-center p-4">
        <DialogPrimitive.Popup
          className={cn(
            "relative row-start-2 flex max-h-full w-full max-w-[420px] flex-col overflow-y-auto rounded-3xl bg-raised p-6 text-foreground outline-none transition-[scale,opacity] duration-200 data-ending-style:opacity-0 data-starting-style:opacity-0 motion-safe:data-ending-style:scale-98 motion-safe:data-starting-style:scale-98",
            className,
          )}
          {...props}
        >
          {children}
          <DialogPrimitive.Close aria-label="Close" className="absolute top-6 right-5 rounded-full" render={<Button size="icon" variant="ghost" />}>
            <XIcon />
          </DialogPrimitive.Close>
        </DialogPrimitive.Popup>
      </DialogPrimitive.Viewport>
    </DialogPrimitive.Portal>
  );
}

export function DialogTitle({ className, ...props }: DialogPrimitive.Title.Props): React.ReactElement {
  return <DialogPrimitive.Title className={cn("text-[17px] leading-8 font-medium tracking-tight", className)} {...props} />;
}

export function DialogDescription({ className, ...props }: DialogPrimitive.Description.Props): React.ReactElement {
  return <DialogPrimitive.Description className={cn("text-balance text-muted-foreground", className)} {...props} />;
}
