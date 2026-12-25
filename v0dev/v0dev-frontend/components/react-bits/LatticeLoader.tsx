/* Lattice Loader from React Bits (reactbits.dev), under the licence in ./LICENSE.md.
   Changed: only the lattice itself, because V1 has its own label and clock. Its keyframes are in globals.css. */
import type { CSSProperties } from "react";

import { cn } from "@/lib/utils";

/** When each cell lights up, going round the edge. The middle one stays quiet. */
const ORBIT = [0, 1, 2, 7, null, 3, 6, 5, 4];
const STEP = 108;
const CYCLE = STEP * 8;

export function LatticeLoader({ cell = 4, className }: { cell?: number; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn("grid shrink-0 grid-cols-[repeat(3,var(--cell))] gap-[calc(var(--cell)*0.4)]", className)}
      style={{ "--cell": `${cell}px` } as CSSProperties}
    >
      {ORBIT.map((turn, index) => (
        <span
          key={index}
          className={cn("size-(--cell) rounded-full bg-current", turn === null ? "opacity-10" : "lattice-cell")}
          style={turn === null ? undefined : { animationDuration: `${CYCLE}ms`, animationDelay: `${turn * STEP - CYCLE * 2}ms` }}
        />
      ))}
    </span>
  );
}
