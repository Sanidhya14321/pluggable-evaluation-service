/**
 * Live widgets for the landing and about pages. Every number comes from the API (stored runs,
 * releases and conformance checks); when there is none, the widget says so, and when the API
 * is down it says that. Nothing here is a sample.
 */
import { Activity, ArrowUpRight, BookOpen, ChartNoAxesColumnIncreasing, MessageSquare } from "lucide-react";
import Link from "next/link";
import { cache } from "react";

import { CertBadge } from "@/components/release";
import { Muted } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/format";
import type { Component, Release } from "@/lib/schemas";

export const OPTIONS = [
  { plugin: "rag", title: "RAG bot", brief: "Option A", what: "Answers policy questions from retrieved documents, and refuses what they don't cover." },
  { plugin: "chat", title: "Scoped chatbot", brief: "Option B", what: "A bank FAQ assistant behind an OpenAI-compatible streaming endpoint, tested with a seeded simulated user." },
  { plugin: "ml", title: "ML classifiers", brief: "Option C", what: "Two income classifiers on UCI Adult, judged on accuracy, calibration, fairness and drift." },
] as const;

/** Reading needs sign-in in production (EVAL_PUBLIC_READ=0): the API client redirects on 401. */
export class SignInRequired extends Error {}

export async function safe<T>(p: Promise<T>): Promise<T | Error> {
  try {
    return await p;
  } catch (e) {
    const digest = (e as { digest?: string }).digest ?? "";
    if (digest.startsWith("NEXT_REDIRECT") && /[;/]signin\?/.test(digest)) {
      return new SignInRequired("sign in to see live status");
    }
    if (digest.startsWith("NEXT_REDIRECT") || digest.startsWith("NEXT_HTTP_ERROR")) throw e;
    return e as Error;
  }
}

function Unavailable({ error }: { error: Error }) {
  if (error instanceof SignInRequired) {
    return (
      <Muted>
        Reports are visible to signed-in viewers. <Link href="/signin?callbackUrl=%2F">Sign in with GitHub</Link> to see
        live status.
      </Muted>
    );
  }
  return <Muted>Live status unavailable: {error.message}</Muted>;
}

export const latestRelease = cache(async (): Promise<Release | null | Error> => {
  const r = await safe(api.releases());
  return r instanceof Error ? r : (r[0] ?? null);
});

function Stat({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="live-stat">
      <dt className="text-sm text-muted-fg">{label}</dt>
      <dd className="text-sm font-semibold">{children}</dd>
    </div>
  );
}

export async function LiveStrip() {
  const [rel, conf] = await Promise.all([latestRelease(), safe(api.conformance())]);

  const report = conf instanceof Error ? null : conf.report;
  const release = rel instanceof Error ? null : rel;
  const required = release ? release.components.filter((c) => c.required) : [];
  const optional = release ? release.components.filter((c) => !c.required) : [];
  const done = required.filter((c) => c.certified).length;
  return (
    <section aria-label="Live status figures" className="live-panel min-w-0">
      <h2><Activity aria-hidden="true" className="size-4 text-link" /> Live status</h2>
      {rel instanceof Error ? <p className="p-4"><Unavailable error={rel} /></p> : <dl>
        <Stat label="Latest release">
          {rel ? <Link href={`/releases/${rel.id}`}><CertBadge certified={rel.certified} /></Link> : <Muted>none recorded</Muted>}
        </Stat>
        <Stat label="Required components certified">
          {rel ? (
            <span className="tabular-nums">
              {done} / {required.length}
              {optional.length ? (
                <span className="block text-xs font-normal text-muted-fg">
                  optional: {optional.filter((c) => c.certified).length} / {optional.length} (never blocks)
                </span>
              ) : null}
            </span>
          ) : (
            <Muted>—</Muted>
          )}
        </Stat>
        <Stat label="Last release run">{rel ? fmtTime(rel.created_at) : <Muted>—</Muted>}</Stat>
        <Stat label="Conformance">
          {report ? (
            <Link href="/conformance" className="tabular-nums">
              {report.summary.PASS} / {report.summary.total} rules pass
            </Link>
          ) : (
            <Muted>{conf instanceof Error ? "unavailable" : "not checked yet"}</Muted>
          )}
        </Stat>
      </dl>}
    </section>
  );
}

function componentFor(rel: Release | null, plugin: string): Component | undefined {
  return rel?.components.find((c) => c.plugin === plugin);
}

const OPTION_ICONS = { rag: BookOpen, chat: MessageSquare, ml: ChartNoAxesColumnIncreasing };

export async function OptionCards({ detailed = false }: { detailed?: boolean }) {
  const rel = await latestRelease();
  return (
    <ul className="divide-y divide-border border-y border-border">
      {OPTIONS.map((o) => {
        const c = rel instanceof Error ? undefined : componentFor(rel, o.plugin);
        const Icon = OPTION_ICONS[o.plugin];
        return (
          <li key={o.plugin} className="grid min-w-0 gap-3 py-4 sm:grid-cols-[minmax(10rem,1fr)_minmax(0,2fr)] sm:items-start sm:gap-6 sm:py-5">
            <div className="flex min-w-0 items-center gap-3">
              <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-accent-soft text-link"><Icon aria-hidden="true" className="size-5" /></span>
              <h3 className="font-semibold">{o.title}</h3>
            </div>
            <div className="grid gap-2">
              <p className="text-sm leading-relaxed text-muted-fg">{o.what}</p>
              {c ? (
                <>
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                    <CertBadge certified={c.certified} error={c.error} />
                    <span className="font-mono text-xs break-all text-muted-fg">{c.set}</span>
                    {c.run_id ? (
                      <Link href={`/runs/${c.run_id}`} className="inline-flex items-center gap-1 text-sm font-semibold">
                        View run <ArrowUpRight aria-hidden="true" className="size-3.5" />
                      </Link>
                    ) : <Muted>No run recorded</Muted>}
                  </div>
                  {detailed && c.decision_reason ? <p className="text-sm">{c.decision_reason}</p> : null}
                </>
              ) : rel instanceof Error ? <Unavailable error={rel} /> : <Muted>Not in the latest release</Muted>}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

const STEPS = [
  ["Frozen test set", "versioned, checksummed, every case reviewed before it can be published"],
  ["Connector", "calls the application under test; records output, raw response, latency"],
  ["Checks", "one function each: pass, fail, N/A or error, with a reason and evidence"],
  ["Verdict", "thresholds from config; any required fail or error → not certified (exit 1)"],
  ["Report", "run → failing check → failing case, in two clicks"],
] as const;

/** The ordered list keeps the workflow readable on narrow screens. */
export function RunFlow() {
  return (
    <ol className="run-flow">
      {STEPS.map(([step, description], index) => (
        <li key={step}>
          <span aria-hidden="true" className="run-flow-number">{index + 1}</span>
          <div>
            <strong>{step}</strong>
            <p className="mt-1 text-sm leading-relaxed text-muted-fg">{description}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}
