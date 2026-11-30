import { BadgeCheck } from "lucide-react";
import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import Link from "next/link";
import type { ReactNode } from "react";

import { REPO_URL } from "@/components/about";
import { AuthStatus } from "@/components/auth-status";
import { ThemeToggle } from "@/components/client-bits";
import { NavLinks } from "@/components/nav";
import "./globals.css";
import { Providers } from "./providers";

export const metadata: Metadata = {
  title: { default: "evalcore", template: "%s · evalcore" },
  description: "Release certification for AI applications: runs, checks, cases and test-set review.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default async function RootLayout({ children }: { children: ReactNode }) {
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="flex min-h-dvh flex-col">
        <Providers nonce={nonce}>
          <a
            href="#main"
            className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-bg focus:px-3 focus:py-2"
          >
            Skip to content
          </a>
          <header className="sticky top-0 z-40 border-b border-border bg-bg/90 backdrop-blur supports-[backdrop-filter]:bg-bg/75">
            <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
              <Link href="/" className="flex items-center gap-2 text-fg no-underline">
                <span aria-hidden="true" className="grid size-7 place-items-center rounded-md bg-fg text-bg">
                  <BadgeCheck className="size-4" />
                </span>
                <span className="flex flex-col leading-tight">
                  <span className="font-semibold tracking-tight">evalcore</span>
                  <span className="hidden text-xs text-muted-fg md:inline">AI release certification</span>
                </span>
              </Link>
              <nav aria-label="Main" className="order-3 w-full sm:order-none sm:w-auto sm:flex-1">
                <NavLinks />
              </nav>
              <div className="ml-auto flex items-center gap-1 sm:ml-0">
                <AuthStatus />
                <ThemeToggle />
              </div>
            </div>
          </header>
          <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-4 py-8">
            {children}
          </main>
          <footer className="border-t border-border">
            <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-4 text-xs text-muted-fg">
              <p>Four verdicts only: pass, fail, N/A (never 0), error (counts as fail). Latency as p50/p95.</p>
              <a href={REPO_URL} rel="noreferrer">
                Source and documentation
              </a>
            </div>
          </footer>
        </Providers>
      </body>
    </html>
  );
}
