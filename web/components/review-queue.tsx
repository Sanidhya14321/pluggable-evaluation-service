"use client";

/**
 * One case at a time. j/→ next, k/← previous, a approve, e edit, r reject. The current case is
 * in the URL (?case=<id>) so a review position can be shared.
 *
 * Writes go to /api/review, which forwards to evalcore with the signed-in user's token;
 * evalcore enforces the reviewer role and takes reviewed_by from the token. Showing the actions
 * only to reviewers is a convenience, not the control.
 */
import { CheckCircle2, ChevronLeft, ChevronRight, Lock, Pencil, Upload, XCircle } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useId, useState, useTransition } from "react";

import type { Draft, DraftCase } from "@/lib/schemas";
import { SourceBadge } from "./honesty";
import { JsonPanel } from "./text";
import { Button, Card, cx } from "./ui/primitives";

export type Reviewer = { login: string; canReview: boolean } | null;

const NEED_ROLE = "Approve, edit, reject and publish need the reviewer role.";
const NEED_SIGN_IN = "Sign in as a reviewer to approve, edit, reject or publish.";

type Result = { ok: boolean; message?: string; error?: string };

async function send(body: Record<string, unknown>): Promise<Result> {
  const res = await fetch("/api/review", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  return (await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }))) as Result;
}

function Editor({ c, onSave, onCancel }: { c: DraftCase; onSave: (i: unknown, e: unknown) => void; onCancel: () => void }) {
  const [input, setInput] = useState(JSON.stringify(c.input, null, 2));
  const [expected, setExpected] = useState(JSON.stringify(c.expected, null, 2));
  const [error, setError] = useState<string | null>(null);
  const ids = { i: useId(), e: useId() };
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(ev) => {
        ev.preventDefault();
        try {
          onSave(JSON.parse(input), JSON.parse(expected));
        } catch {
          setError("Both fields must be valid JSON objects.");
        }
      }}
    >
      <label htmlFor={ids.i} className="text-sm font-medium">Input (JSON)</label>
      <textarea id={ids.i} value={input} onChange={(e) => setInput(e.target.value)} rows={6} className="min-w-0 rounded-lg border border-border bg-bg p-3 font-mono text-sm" />
      <label htmlFor={ids.e} className="text-sm font-medium">Expected (JSON)</label>
      <textarea id={ids.e} value={expected} onChange={(e) => setExpected(e.target.value)} rows={6} className="min-w-0 rounded-lg border border-border bg-bg p-3 font-mono text-sm" />
      {error ? <p role="alert" className="text-sm text-fail-fg">{error}</p> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary">Save (case becomes unreviewed)</Button>
        <Button type="button" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

export function ReviewQueue({ draft, reviewer }: { draft: Draft; reviewer: Reviewer }) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const ids = draft.cases.map((c) => c.id);
  const firstOpen = draft.cases.find((c) => !c.is_reviewed)?.id ?? ids[0];
  const current = ids.includes(params.get("case") ?? "") ? params.get("case")! : firstOpen;
  const index = current ? ids.indexOf(current) : -1;
  const c = index >= 0 ? draft.cases[index] : undefined;
  const [notice, setNotice] = useState<Result | null>(null);
  const [editing, setEditing] = useState(false);
  const [pending, start] = useTransition();
  const canReview = !!reviewer?.canReview;
  const why = reviewer ? NEED_ROLE : NEED_SIGN_IN;

  const go = useCallback(
    (delta: number) => {
      const next = ids[Math.min(ids.length - 1, Math.max(0, index + delta))];
      if (next && next !== current) {
        setEditing(false);
        router.replace(`${pathname}?case=${encodeURIComponent(next)}`, { scroll: false });
      }
    },
    [ids, index, current, pathname, router],
  );

  const run = useCallback(
    (body: Record<string, unknown>, after?: () => void) => {
      if (!canReview) return setNotice({ ok: false, error: why });
      start(async () => {
        const r = await send({ name: draft.name, ...body });
        setNotice(r);
        if (r.ok) {
          if (after) after();
          if (body.action !== "publish") router.refresh();
        }
      });
    },
    [canReview, why, draft.name, router],
  );

  const approve = useCallback(() => c && run({ action: "approve", case_ids: [c.id] }, () => go(1)), [c, run, go]);
  const reject = useCallback(() => c && run({ action: "reject", case_ids: [c.id] }), [c, run]);
  const edit = useCallback(() => (canReview ? setEditing(true) : setNotice({ ok: false, error: why })), [canReview, why]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.metaKey || e.ctrlKey || e.altKey || t?.closest("input, textarea, select, [contenteditable]")) return;
      const k = e.key.toLowerCase();
      if (k === "j" || k === "arrowright") go(1);
      else if (k === "k" || k === "arrowleft") go(-1);
      else if (k === "a") approve();
      else if (k === "e") edit();
      else if (k === "r") reject();
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, approve, edit, reject]);

  return (
    <div className="flex min-w-0 flex-col gap-4">
      {!canReview ? (
        <div role="note" className="flex items-start gap-2 rounded-lg bg-warn-bg p-3 text-sm text-warn-fg">
          <Lock aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <p>
            You are viewing this queue read-only{reviewer ? ` as ${reviewer.login}` : ""}. {why}
          </p>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => go(-1)} disabled={index <= 0} aria-keyshortcuts="k ArrowLeft">
          <ChevronLeft aria-hidden="true" className="size-4" /> Prev
        </Button>
        <span className="text-sm tabular-nums" aria-live="polite">
          Case {index + 1} of {ids.length}
        </span>
        <Button onClick={() => go(1)} disabled={index >= ids.length - 1} aria-keyshortcuts="j ArrowRight">
          Next <ChevronRight aria-hidden="true" className="size-4" />
        </Button>
        <ol className="flex flex-wrap gap-1" aria-label="All cases">
          {draft.cases.map((x, i) => (
            <li key={x.id}>
              <button
                type="button"
                onClick={() => router.replace(`${pathname}?case=${encodeURIComponent(x.id)}`, { scroll: false })}
                aria-current={i === index ? "true" : undefined}
                aria-label={`${i + 1}${x.is_reviewed ? " ✓" : ""}: case ${x.id}, ${x.is_reviewed ? "reviewed" : x.edited_after_review ? "edited after review" : "not reviewed"}`}
                className={cx(
                  "h-6 min-w-6 rounded px-1 text-[10px] font-semibold",
                  x.is_reviewed ? "bg-pass-bg text-pass-fg" : "bg-muted text-fg",
                  i === index && "ring-2 ring-focus",
                )}
              >
                {i + 1}
                {x.is_reviewed ? " ✓" : ""}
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
          {editing ? (
            <Editor
              c={c}
              onCancel={() => setEditing(false)}
              onSave={(input, expected) => run({ action: "edit", case_id: c.id, input, expected }, () => setEditing(false))}
            />
          ) : (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <JsonPanel title="Input" value={c.input} open />
              <JsonPanel title="Expected" value={c.expected} open />
            </div>
          )}
          {canReview && !editing ? (
            <div className="flex flex-wrap gap-2">
              <Button onClick={approve} disabled={pending || c.is_reviewed}>
                <CheckCircle2 aria-hidden="true" className="size-4" /> Approve <kbd className="text-xs">a</kbd>
              </Button>
              <Button onClick={edit} disabled={pending}>
                <Pencil aria-hidden="true" className="size-4" /> Edit <kbd className="text-xs">e</kbd>
              </Button>
              <Button onClick={reject} disabled={pending}>
                <XCircle aria-hidden="true" className="size-4" /> Reject <kbd className="text-xs">r</kbd>
              </Button>
            </div>
          ) : null}
          <p role="status" aria-live="polite" className={cx("text-sm", notice?.ok ? "text-pass-fg" : "text-fail-fg")}>
            {notice ? (notice.ok ? notice.message : notice.error) : ""}
          </p>
        </Card>
      ) : (
        <p className="text-sm text-muted-fg">This draft has no cases.</p>
      )}

      <Card className="flex flex-col gap-2">
        {canReview ? (
          <div className="flex flex-wrap items-center gap-3">
            <Button
              variant="primary"
              disabled={pending || draft.publish_blocker !== null}
              aria-describedby="publish-why"
              onClick={() => run({ action: "publish" }, () => router.push(`/testsets?published=${encodeURIComponent(draft.name)}`))}
            >
              <Upload aria-hidden="true" className="size-4" /> Publish as a new version
            </Button>
            <span className="text-sm">
              {draft.counts.reviewed}/{draft.counts.cases} reviewed
            </span>
          </div>
        ) : (
          <p className="text-sm">
            {draft.counts.reviewed}/{draft.counts.cases} reviewed. Publishing needs the reviewer role.
          </p>
        )}
        <p id="publish-why" className="text-sm break-words text-muted-fg">
          {draft.publish_blocker ? `Publishing is disabled: ${draft.publish_blocker}` : "Every case is reviewed: ready to publish."}
        </p>
      </Card>
      <p className="text-xs text-muted-fg">
        Keyboard: <kbd>j</kbd>/<kbd>→</kbd> next · <kbd>k</kbd>/<kbd>←</kbd> previous · <kbd>a</kbd> approve · <kbd>e</kbd> edit ·{" "}
        <kbd>r</kbd> reject
      </p>
    </div>
  );
}
