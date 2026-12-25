import Link from "next/link";

import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main className="grid min-h-dvh place-content-center justify-items-center gap-4 text-center">
      <p>This page doesn&apos;t exist.</p>
      <Button variant="secondary" render={<Link href="/" />}>Back home</Button>
    </main>
  );
}
