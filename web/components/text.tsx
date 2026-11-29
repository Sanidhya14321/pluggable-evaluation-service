/**
 * Untrusted text (LLM answers, chunks, transcripts, raw JSON) is rendered as React text nodes:
 * React escapes it, and nothing here ever produces HTML from it.
 */
import type { ReactNode } from "react";

export function TextBlock({ text, className = "" }: { text: string; className?: string }) {
  return <p className={`text-sm break-words whitespace-pre-wrap ${className}`}>{text}</p>;
}

export function JsonPanel({ title, value, open = false }: { title: ReactNode; value: unknown; open?: boolean }) {
  const body = value === undefined || value === null ? "null" : JSON.stringify(value, null, 2);
  return (
    <details open={open} className="min-w-0 rounded-md border border-border">
      <summary className="cursor-pointer px-3 py-2 text-sm font-medium">{title}</summary>
      <pre className="max-h-96 overflow-auto border-t border-border px-3 py-2 font-mono text-xs break-words whitespace-pre-wrap">
        {body}
      </pre>
    </details>
  );
}
