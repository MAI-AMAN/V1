import { CircleNotchIcon, type IconProps } from "@phosphor-icons/react";

import { cn } from "@/lib/utils";

export function Spinner({ className, ...props }: IconProps) {
  return <CircleNotchIcon aria-label="Loading" className={cn("animate-spin", className)} role="status" {...props} />;
}
