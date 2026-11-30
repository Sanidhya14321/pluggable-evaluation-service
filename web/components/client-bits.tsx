"use client";

import { Check, Copy, Moon, RotateCw, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import { useRouter } from "next/navigation";
import { useEffect, useState, useTransition } from "react";

import { shortHash } from "@/lib/format";
import { Button } from "./ui/primitives";

/** Short checksum with a copy button that copies the full value. */
export function Checksum({ value, n = 12 }: { value: string; n?: number }) {
  const [copied, setCopied] = useState(false);
  return (
    <span className="inline-flex max-w-full flex-wrap items-center gap-1">
      <code className="font-mono text-xs" title={value}>
        {shortHash(value, n)}
      </code>
      <button
        type="button"
        className="rounded p-1 hover:bg-muted"
        aria-label={copied ? "Checksum copied" : `Copy full checksum ${value}`}
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(value);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          } catch {
            setCopied(false);
          }
        }}
      >
        {copied ? <Check aria-hidden="true" className="size-3.5" /> : <Copy aria-hidden="true" className="size-3.5" />}
      </button>
      <span aria-live="polite" className="sr-only">
        {copied ? "Copied" : ""}
      </span>
    </span>
  );
}

export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- hydration guard: the theme is only known on the client
  useEffect(() => setMounted(true), []);
  const dark = mounted && resolvedTheme === "dark";
  return (
    <Button
      variant="ghost"
      aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
      onClick={() => setTheme(dark ? "light" : "dark")}
    >
      {dark ? <Sun aria-hidden="true" className="size-4" /> : <Moon aria-hidden="true" className="size-4" />}
    </Button>
  );
}

/** Retry for server-rendered views: re-fetches on the server, then resets the boundary. */
export function RetryButton({ reset }: { reset: () => void }) {
  const router = useRouter();
  const [pending, start] = useTransition();
  return (
    <Button
      onClick={() =>
        start(() => {
          router.refresh();
          reset();
        })
      }
      disabled={pending}
    >
      <RotateCw aria-hidden="true" className="size-4" />
      {pending ? "Retrying…" : "Retry"}
    </Button>
  );
}
