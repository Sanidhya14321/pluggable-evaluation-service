"use client";

/**
 * One case at a time. j/→ next, k/← previous, a approve, e edit, r reject. The current case is
 * in the URL (?case=<id>) so a review position can be shared. Approve / edit / reject / publish
 * are decided server-side; this component only shows whether they are available and why not.
 */
import { CheckCircle2, ChevronLeft, ChevronRight, Lock, Pencil, Upload, XCircle } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import type { Draft } from "@/lib/schemas";
import { SourceBadge } from "./honesty";
import { JsonPanel } from "./text";
import { Button, Card, cx } from "./ui/primitives";

const SIGN_IN = "Reviewer sign-in is required to approve, edit, reject or publish.";

export function ReviewQueue({ draft, reviewer }: { draft: Draft; reviewer: string | null }) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const ids = draft.cases.map((c) => c.id);
  const firstOpen = draft.cases.find((c) => !c.is_reviewed)?.id ?? ids[0];
  const current = ids.includes(params.get("case") ?? "") ? params.get("case")! : firstOpen;
  const index = current ? ids.indexOf(current) : -1;
  const c = index >= 0 ? draft.cases[index] : undefined;
  const [notice, setNotice] = useState<string | null>(null);

  const go = useCallback(
    (delta: number) => {
      const next = ids[Math.min(ids.length - 1, Math.max(0, index + delta))];
      if (next && next !== current) router.replace(`${pathname}?case=${encodeURIComponent(next)}`, { scroll: false });
    },
    [ids, index, current, pathname, router],
  );

  const act = useCallback(
    (what: string) => setNotice(reviewer ? `${what}: not available yet.` : `${what}: ${SIGN_IN}`),
    [reviewer],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.metaKey || e.ctrlKey || e.altKey || t?.closest("input, textarea, select, [contenteditable]")) return;
      const k = e.key.toLowerCase();
      if (k === "j" || k === "arrowright") go(1);
      else if (k === "k" || k === "arrowleft") go(-1);
      else if (k === "a") act("Approve");
      else if (k === "e") act("Edit");
      else if (k === "r") act("Reject");
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, act]);

  const publishReason = draft.publish_blocker ?? (reviewer ? null : SIGN_IN);

  return (
    <div className="flex flex-col gap-4">
      {!reviewer ? (
        <div role="note" className="flex items-start gap-2 rounded-lg bg-warn-bg p-3 text-sm text-warn-fg">
          <Lock aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <p>You are viewing this queue read-only. {SIGN_IN}</p>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => go(-1)} disabled={index <= 0} aria-label="Previous case (k)">
          <ChevronLeft aria-hidden="true" className="size-4" /> Prev
        </Button>
        <span className="text-sm tabular-nums" aria-live="polite">
          Case {index + 1} of {ids.length}
        </span>
        <Button onClick={() => go(1)} disabled={index >= ids.length - 1} aria-label="Next case (j)">
          Next <ChevronRight aria-hidden="true" className="size-4" />
        </Button>
        <ol className="flex flex-wrap gap-1" aria-label="All cases">
          {draft.cases.map((x, i) => (
            <li key={x.id}>
              <button
                type="button"
                onClick={() => router.replace(`${pathname}?case=${encodeURIComponent(x.id)}`, { scroll: false })}
                aria-current={i === index ? "true" : undefined}
                aria-label={`Case ${x.id}, ${x.is_reviewed ? "reviewed" : x.edited_after_review ? "edited after review" : "not reviewed"}`}
                className={cx(
                  "size-6 rounded text-[10px] font-semibold",
                  x.is_reviewed ? "bg-pass-bg text-pass-fg" : "bg-muted text-fg",
                  i === index && "ring-2 ring-focus",
                )}
              >
                {x.is_reviewed ? "✓" : i + 1}
              </button>
            </li>
          ))}
        </ol>
      </div>

      {c ? (
        <Card className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-mono font-semibold">{c.id}</h2>
            <SourceBadge source={c.source} />
            {c.is_reviewed ? (
              <span className="text-sm text-pass-fg">Reviewed by {c.reviewed_by}</span>
            ) : c.edited_after_review ? (
              <span className="text-sm text-warn-fg">Edited after review by {c.reviewed_by}: needs re-review</span>
            ) : (
              <span className="text-sm text-muted-fg">Not reviewed</span>
            )}
            {c.tags.length ? <span className="text-xs text-muted-fg">tags: {c.tags.join(", ")}</span> : null}
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <JsonPanel title="Input" value={c.input} open />
            <JsonPanel title="Expected" value={c.expected} open />
          </div>
          <div className="flex flex-wrap gap-2" aria-describedby="review-why">
            <Button aria-disabled={!reviewer} onClick={() => act("Approve")}>
              <CheckCircle2 aria-hidden="true" className="size-4" /> Approve <kbd className="text-xs">a</kbd>
            </Button>
            <Button aria-disabled={!reviewer} onClick={() => act("Edit")}>
              <Pencil aria-hidden="true" className="size-4" /> Edit (new draft) <kbd className="text-xs">e</kbd>
            </Button>
            <Button aria-disabled={!reviewer} onClick={() => act("Reject")}>
              <XCircle aria-hidden="true" className="size-4" /> Reject <kbd className="text-xs">r</kbd>
            </Button>
          </div>
          <p id="review-why" className="text-sm text-muted-fg" aria-live="polite">
            {notice ?? (reviewer ? "" : SIGN_IN)}
          </p>
        </Card>
      ) : (
        <p className="text-sm text-muted-fg">This draft has no cases.</p>
      )}

      <Card className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="primary" disabled={publishReason !== null} aria-describedby="publish-why">
            <Upload aria-hidden="true" className="size-4" /> Publish as v{(draft.parent_version ?? 0) + 1}
          </Button>
          <span className="text-sm">
            {draft.counts.reviewed}/{draft.counts.cases} reviewed
          </span>
        </div>
        <p id="publish-why" className="text-sm break-words text-muted-fg">
          {publishReason ? `Publishing is disabled: ${publishReason}` : "Ready to publish."}
        </p>
        {draft.publish_blocker && !reviewer ? <p className="text-sm text-muted-fg">{SIGN_IN}</p> : null}
      </Card>
      <p className="text-xs text-muted-fg">
        Keyboard: <kbd>j</kbd>/<kbd>→</kbd> next · <kbd>k</kbd>/<kbd>←</kbd> previous · <kbd>a</kbd> approve · <kbd>e</kbd> edit ·{" "}
        <kbd>r</kbd> reject
      </p>
    </div>
  );
}
