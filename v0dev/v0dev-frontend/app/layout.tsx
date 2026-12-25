import type { Metadata } from "next";
import localFont from "next/font/local";

import { KeyProvider } from "@/components/key-dialog";
import { TooltipProvider } from "@/components/ui/tooltip";

import "./globals.css";

const geist = localFont({ src: "./fonts/GeistVF.woff", variable: "--font-geist", weight: "100 900" });

export const metadata: Metadata = {
  title: "v0dev",
  description: "Turn a screen recording or a sentence into a website",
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
