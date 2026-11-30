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
          <header className="site-header">
            <div className="site-width site-bar">
              <Link href="/" className="site-brand" aria-label="evalcore home">
                <span aria-hidden="true" className="site-mark"><BadgeCheck className="size-5" /></span>
                evalcore
              </Link>
              <NavLinks />
              <div className="site-actions">
                <AuthStatus />
                <ThemeToggle />
              </div>
            </div>
          </header>
          <main id="main" className="site-width min-w-0 flex-1 py-7 sm:py-10 lg:py-12">
            {children}
          </main>
          <footer className="border-t border-border">
            <div className="site-width flex flex-wrap items-center justify-between gap-x-6 gap-y-3 py-5 text-sm text-muted-fg">
              <Link href="/about" className="font-semibold text-fg no-underline hover:underline">About evalcore</Link>
              <a href={REPO_URL} rel="noreferrer">Source and documentation</a>
            </div>
          </footer>
        </Providers>
      </body>
    </html>
  );
}
