import type { ReactElement } from "react";

import { Tooltip, TooltipPopup, TooltipTrigger } from "@/components/ui/tooltip";

export function Hint({ text, children, side }: { text: React.ReactNode; children: ReactElement; side?: "top" | "bottom" | "right" }) {
  return (
    <Tooltip>
      <TooltipTrigger render={children} />
      <TooltipPopup side={side}>{text}</TooltipPopup>
    </Tooltip>
  );
}
