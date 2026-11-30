/**
 * Live widgets for the landing and about pages. Every number comes from the API (stored runs,
 * releases and conformance checks); when there is none, the widget says so, and when the API
 * is down it says that. Nothing here is a sample.
 */
import Link from "next/link";

import { CertBadge } from "@/components/release";
import { Card, Muted } from "@/components/ui/primitives";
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

async function safe<T>(p: Promise<T>): Promise<T | Error> {
  try {
    return await p;
  } catch (e) {
    const digest = (e as { digest?: string }).digest ?? "";
    if (digest.startsWith("NEXT_REDIRECT") && digest.includes("/api/auth/signin")) {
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
        Reports are visible to signed-in viewers. <Link href="/api/auth/signin?callbackUrl=%2F">Sign in with GitHub</Link> to see
        live status.
      </Muted>
    );
  }
  return <Muted>Live status unavailable: {error.message}</Muted>;
}

export async function latestRelease(): Promise<Release | null | Error> {
  const r = await safe(api.releases());
  return r instanceof Error ? r : (r[0] ?? null);
}

function Stat({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <dt className="text-xs text-muted-fg uppercase">{label}</dt>
      <dd className="text-sm font-semibold">{children}</dd>
    </div>
  );
}

export async function LiveStrip() {
  const [rel, conf] = await Promise.all([latestRelease(), safe(api.conformance())]);
  if (rel instanceof Error) {
    return <Card role="status"><Unavailable error={rel} /></Card>;
  }
  const report = conf instanceof Error ? null : conf.report;
  const required = rel ? rel.components.filter((c) => c.required) : [];
  const optional = rel ? rel.components.filter((c) => !c.required) : [];
  const done = required.filter((c) => c.certified).length;
  return (
    <Card aria-label="Live status figures" className="grid grid-cols-2 gap-4 sm:grid-cols-4">
      <dl className="contents">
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
      </dl>
    </Card>
  );
}

function componentFor(rel: Release | null, plugin: string): Component | undefined {
  return rel?.components.find((c) => c.plugin === plugin);
}

export async function OptionCards({ detailed = false }: { detailed?: boolean }) {
  const rel = await latestRelease();
  return (
    <ul className="grid grid-cols-1 gap-4 md:grid-cols-3">
      {OPTIONS.map((o) => {
        const c = rel instanceof Error ? undefined : componentFor(rel, o.plugin);
        return (
          <li key={o.plugin}>
            <Card className="flex h-full flex-col gap-2">
              <p className="text-xs text-muted-fg uppercase">{o.brief}</p>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="font-semibold">{o.title}</h3>
                {c ? <CertBadge certified={c.certified} error={c.error} /> : null}
              </div>
              <p className="text-sm">{o.what}</p>
              {c ? (
                <>
                  <p className="font-mono text-xs break-all text-muted-fg">{c.set}</p>
                  {detailed && c.decision_reason ? <p className="text-sm">{c.decision_reason}</p> : null}
                  {c.run_id ? (
                    <Link href={`/runs/${c.run_id}`} className="mt-auto text-sm">
                      Latest run {c.run_id} →
                    </Link>
                  ) : (
                    <Muted className="mt-auto text-sm">no run recorded</Muted>
                  )}
                </>
              ) : (
                <div className="mt-auto text-sm">
                  {rel instanceof Error ? <Unavailable error={rel} /> : <Muted>not in the latest release</Muted>}
                </div>
              )}
            </Card>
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

/** test set → connector → checks → verdict → report, as an accessible SVG plus the same text. */
export function RunFlow() {
  const w = 150;
  return (
    <figure className="flex flex-col gap-3">
      <div className="overflow-x-auto">
        <svg
          role="img"
          aria-labelledby="flow-title flow-desc"
          viewBox={`0 0 ${STEPS.length * (w + 30) - 30} 70`}
          className="h-auto w-full min-w-[640px] text-fg"
        >
          <title id="flow-title">How a run works</title>
          <desc id="flow-desc">{STEPS.map(([s]) => s).join(", then ")}.</desc>
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
              <path d="M0,0 L10,5 L0,10 z" fill="currentColor" />
            </marker>
          </defs>
          {STEPS.map(([label], i) => {
            const x = i * (w + 30);
            return (
              <g key={label}>
                <rect x={x} y={10} width={w} height={50} rx={8} fill="none" stroke="currentColor" strokeWidth={1.5} />
                <text x={x + w / 2} y={40} textAnchor="middle" fontSize={14} fill="currentColor">
                  {label}
                </text>
                {i < STEPS.length - 1 ? (
                  <line x1={x + w + 2} y1={35} x2={x + w + 26} y2={35} stroke="currentColor" strokeWidth={1.5} markerEnd="url(#arrow)" />
                ) : null}
              </g>
            );
          })}
        </svg>
      </div>
      <figcaption>
        <ol className="grid list-decimal gap-1 pl-5 text-sm sm:grid-cols-2 lg:grid-cols-5">
          {STEPS.map(([s, d]) => (
            <li key={s}>
              <strong>{s}</strong>: <span className="text-muted-fg">{d}</span>
            </li>
          ))}
        </ol>
      </figcaption>
    </figure>
  );
}
