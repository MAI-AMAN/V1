import type { Metadata } from "next";
import localFont from "next/font/local";

import { KeyProvider } from "@/components/key-dialog";
import { TooltipProvider } from "@/components/ui/tooltip";

import "./globals.css";

const geist = localFont({ src: "./fonts/GeistVF.woff", variable: "--font-geist", weight: "100 900" });

// Set by Vercel. Link previews need the full address of their picture.
const address = process.env.VERCEL_PROJECT_PRODUCTION_URL;

export const metadata: Metadata = {
  metadataBase: new URL(address ? `https://${address}` : "http://localhost:3000"),
  title: "v0dev",
  description: "Turn a screen recording or a sentence into a website",
  openGraph: { title: "v0dev", description: "Turn a screen recording or a sentence into a website", type: "website" },
  twitter: { card: "summary_large_image" },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`dark ${geist.variable}`}>
      <body>
        <TooltipProvider delay={300}>
          <KeyProvider>{children}</KeyProvider>
        </TooltipProvider>
      </body>
    </html>
  );
}
