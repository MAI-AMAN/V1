import { ArrowLeftIcon } from "@phosphor-icons/react/dist/ssr";
import type { Metadata } from "next";
import Link from "next/link";

import { PageCompare } from "@/components/compare/page-compare";
import { Button } from "@/components/ui/button";

export const metadata: Metadata = {
  title: "Example rebuild, v0dev",
  description: "A page rebuilt from a screen recording, next to the original",
};

/** A real result saved with the app, so anyone can see what v0dev does without a key or a builder. */
export default function ExamplePage() {
  return (
    <main className="flex h-dvh flex-col p-2">
      <section className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl bg-panel">
        <div className="flex h-12 shrink-0 items-center gap-1 px-2">
          <Button variant="ghost" size="icon" className="rounded-full" aria-label="Home" render={<Link href="/" />}>
            <ArrowLeftIcon />
          </Button>
          <h1 className="truncate font-medium">Example rebuild</h1>
          <span className="ml-2 shrink-0 text-muted-foreground tabular-nums">90% match</span>
          <Button className="ml-auto" render={<Link href="/" />}>Try your own</Button>
        </div>
        <div className="min-h-0 flex-1">
          <PageCompare before="/example/original.jpg" after="/example/rebuilt.jpg" />
        </div>
      </section>
    </main>
  );
}
