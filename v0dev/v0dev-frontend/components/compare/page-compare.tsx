"use client";

import { useState } from "react";

import { useSize } from "@/lib/use-size";

import { Compare } from "./Compare";

/** Two tall page images that scroll together under one draggable divider. */
export function PageCompare({ before, after }: { before: string; after: string }) {
  const [ref, size] = useSize<HTMLDivElement>();
  const [scroll, setScroll] = useState(0);
  const [heights, setHeights] = useState({ before: 0, after: 0 });
  const total = Math.max(heights.before, heights.after, size.height);

  const side = (src: string, key: "before" | "after") => (
    // eslint-disable-next-line @next/next/no-img-element -- served by the local API
    <img
      key={src}
      src={src}
      alt=""
      draggable={false}
      className="w-full max-w-none"
      style={{ transform: `translateY(${-scroll}px)` }}
      onLoad={(event) => {
        const height = event.currentTarget.offsetHeight;
        setHeights((previous) => ({ ...previous, [key]: height }));
      }}
    />
  );

  return (
    <div ref={ref} className="scroll-thin h-full overflow-y-auto bg-[#2b2b2b]" onScroll={(event) => setScroll(event.currentTarget.scrollTop)}>
      <div style={{ height: total }}>
        <div className="sticky top-0">
          {size.width > 0 ? (
            <Compare w={size.width} h={size.height} tags={["Original", "Rebuilt"]} before={side(before, "before")} after={side(after, "after")} />
          ) : null}
        </div>
      </div>
    </div>
  );
}
