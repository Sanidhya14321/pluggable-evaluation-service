import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import Link from "next/link";
import type { ReactNode } from "react";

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
      <body className="min-h-dvh">
        <Providers nonce={nonce}>
          <a
            href="#main"
            className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-bg focus:px-3 focus:py-2"
          >
            Skip to content
          </a>
          <header className="border-b border-border">
            <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
              <Link href="/" className="font-semibold text-fg no-underline">
                evalcore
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
          <main id="main" className="mx-auto max-w-6xl px-4 py-6">
            {children}
          </main>
        </Providers>
      </body>
    </html>
  );
}
