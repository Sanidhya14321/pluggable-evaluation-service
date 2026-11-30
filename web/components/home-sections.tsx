/**
 * Home page sections: the targets we set and the latest scores against them, test-suite health,
 * and what the system is built on and why. Numbers come from the API (stored runs, CI history);
 * targets are the thresholds each run was judged against. The prose is from the repo's docs.
 */
import Link from "next/link";

import { LowConfidencePill, StatusBadge, ThresholdText } from "@/components/honesty";
import { safe, SignInRequired, latestRelease } from "@/components/landing";
import { Card, Muted } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtCi, fmtTime, fmtValue } from "@/lib/format";
import type { CheckSummary } from "@/lib/schemas";

const COMPONENT_LABEL: Record<string, string> = {
  rag: "RAG bot (Option A)",
  chat: "Scoped chatbot (Option B)",
  ml: "ML classifiers (Option C)",
  assistant: "Assistant (Part 5)",
  echo: "Echo control",
};

function Unavailable({ error }: { error: Error }) {
  return (
    <Muted>
      {error instanceof SignInRequired ? (
        <>
          Scores are visible to signed-in viewers. <Link href="/signin?callbackUrl=%2F">Sign in with GitHub</Link>.
        </>
      ) : (
        <>Scores unavailable: {error.message}</>
      )}
    </Muted>
  );
}

function ScoreRow({ c }: { c: CheckSummary }) {
  return (
    <tr>
      <th scope="row" className="px-3 py-2 text-left font-mono text-xs font-medium break-all">{c.name}</th>
      <td className="px-3 py-2"><ThresholdText threshold={c.threshold} name={c.name} /></td>
      <td className="px-3 py-2 tabular-nums whitespace-nowrap">
        {c.value === null ? <Muted>{c.status === "na" ? "N/A" : "—"}</Muted> : fmtValue(c.value, c.name)}
        {c.ci ? <div className="text-xs text-muted-fg">95% CI {fmtCi(c.ci, c.name)}</div> : null}
        {c.low_confidence ? <LowConfidencePill on /> : null}
      </td>
      <td className="px-3 py-2"><StatusBadge status={c.status} /></td>
    </tr>
  );
}

/** Initial targets (thresholds in configs/thresholds/*.yaml) against the latest stored scores. */
export async function TargetsAndScores() {
  const rel = await latestRelease();
  if (rel instanceof Error) return <Card><Unavailable error={rel} /></Card>;
  if (rel === null) return <Card><Muted>No release recorded yet: targets and scores appear after the first release run.</Muted></Card>;
  const parts = rel.components.filter((c) => c.run_id && c.plugin !== "echo");
  if (parts.length === 0) {
    return <Card><Muted>Release {rel.id} has no application components with a run (only the echo control).</Muted></Card>;
  }
  const reports = await Promise.all(parts.map((c) => safe(api.report(c.run_id!))));
  return (
    <div className="grid gap-4">
      <p className="text-sm text-muted-fg">
        From release <Link href={`/releases/${rel.id}`} className="font-mono">{rel.id}</Link> ({fmtTime(rel.created_at)}).
        Targets are the thresholds set before evaluation (the brief&apos;s starting values, in <code>configs/thresholds/</code>);
        only required checks gate certification.
      </p>
      <div className="grid gap-4 lg:grid-cols-2">
        {parts.map((c, i) => {
          const rep = reports[i]!;
          const gated = rep instanceof Error ? [] : rep.checks.filter((k) => k.required && k.level === "run");
          return (
            <Card key={c.name} className="grid gap-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="font-semibold">{COMPONENT_LABEL[c.plugin] ?? c.name}</h3>
                <Link href={`/runs/${c.run_id}`} className="text-sm">Run {c.run_id} →</Link>
              </div>
              <p className="font-mono text-xs text-muted-fg break-all">{c.set} · {c.required ? "required" : "optional"}</p>
              {rep instanceof Error ? (
                <Unavailable error={rep} />
              ) : (
                <>
                  <p className="text-sm">{rep.decision_reason}</p>
                  {gated.length ? (
                    <div className="overflow-x-auto rounded-lg border border-border">
                      <table className="w-full text-sm">
                        <caption className="sr-only">{c.name}: targets and latest scores</caption>
                        <thead className="bg-muted text-left text-xs text-muted-fg uppercase">
                          <tr>
                            <th scope="col" className="px-3 py-2">Metric</th>
                            <th scope="col" className="px-3 py-2">Target</th>
                            <th scope="col" className="px-3 py-2">Latest</th>
                            <th scope="col" className="px-3 py-2">Verdict</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border">
                          {gated.map((k) => <ScoreRow key={k.name} c={k} />)}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <Muted>No run-level gate recorded on this run.</Muted>
                  )}
                </>
              )}
            </Card>
          );
        })}
      </div>
    </div>
  );
}

/** Latest CI result per test suite, from the stored test history (/quality). */
export async function TestHealth() {
  const res = await safe(api.qualitySummary());
  if (res instanceof Error) return <Card><Unavailable error={res} /></Card>;
  const latest = new Map<string, (typeof res.runs)[number]>();
  for (const r of res.runs) if (!latest.has(r.suite)) latest.set(r.suite, r);
  if (latest.size === 0) return <Card><Muted>No CI results stored yet.</Muted></Card>;
  return (
    <ul className="grid gap-4 sm:grid-cols-3">
      {[...latest.values()].map((r) => (
        <li key={r.suite}>
          <Card className="grid gap-1">
            <p className="text-xs text-muted-fg uppercase">{r.suite}</p>
            <p className="text-2xl font-semibold tabular-nums">
              {r.pass_rate === null ? "—" : `${(r.pass_rate * 100).toFixed(1)}%`}
            </p>
            <p className="text-sm text-muted-fg tabular-nums">
              {r.passed} passed · {r.failed} failed · {r.skipped} skipped
            </p>
            <p className="text-xs text-muted-fg">
              {fmtTime(r.run_at)}
              {r.ci_url ? <> · <a href={r.ci_url} rel="noreferrer">CI run</a></> : null}
            </p>
          </Card>
        </li>
      ))}
    </ul>
  );
}

const KNOWLEDGE: { title: string; href: string; points: string[] }[] = [
  {
    title: "Data, and why",
    href: "/about/options",
    points: [
      "UCI Adult (CC BY 4.0): the official adult.test is held out for evaluation only, pinned by sha256.",
      "BANKING77 + CLINC150 (CC BY 4.0 / 3.0): every chat conversation opens with a verbatim customer question.",
      "Northwind policies (40 docs, provided with the brief) and the bank FAQ are fictional by necessity, and labelled so.",
      "GitHub site policies (CC0) for the real-data RAG set; the GitLab Handbook is All Rights Reserved, so it is never served.",
    ],
  },
  {
    title: "Models",
    href: "/about/stack",
    points: [
      "One pinned LLM at temperature 0 with a response cache, so the same input gives the same output.",
      "Retrieval: bge-small embeddings + BM25 fused with reciprocal rank fusion, on CPU.",
      "Classifiers: calibrated HistGradientBoosting vs logistic regression; the numbers decided which certifies.",
    ],
  },
  {
    title: "Architecture",
    href: "/about/architecture",
    points: [
      "One app-agnostic core; each application type is a plugin (connector + checks), added with no core change.",
      "Vercel frontend → Render API → five services on EC2 behind Caddy; Neon Postgres stores every run.",
      "Every result keeps the test-set checksum, target version, config hash and seed.",
    ],
  },
  {
    title: "Honesty rules",
    href: "/about",
    points: [
      "Four verdicts only: pass, fail, N/A (never 0), error (counts as fail).",
      "95% bootstrap intervals, low-confidence flags, latency as p50/p95 never a mean.",
      "Published test sets are frozen by checksum; LLM-drafted cases need a person's review first.",
    ],
  },
  {
    title: "Security",
    href: "/about/stack",
    points: [
      "GitHub sign-in for people, salted and revocable API keys for machines; roles enforced on the server.",
      "Targets allowlisted (SSRF guard); inputs bounded; LLM output never rendered as HTML; daily token budgets.",
      "Threat model against the OWASP Top 10 and the LLM Top 10, with a test per control (docs/SECURITY.md).",
    ],
  },
  {
    title: "Testing and conformance",
    href: "/conformance",
    points: [
      "pytest, vitest and Playwright + axe on every push; flaky tests tracked per commit.",
      "Every requirement of the brief is a machine-checked rule; failing rules show their reason and evidence.",
      "Daily live certification; drift between runs is attributed to a cause or flagged as a reproducibility failure.",
    ],
  },
];

export function KnowledgeGrid() {
  return (
    <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {KNOWLEDGE.map((k) => (
        <li key={k.title}>
          <Card className="flex h-full flex-col gap-2">
            <h3 className="font-semibold">{k.title}</h3>
            <ul className="list-disc space-y-1 pl-5 text-sm">
              {k.points.map((p) => <li key={p}>{p}</li>)}
            </ul>
            <Link href={k.href} className="mt-auto pt-1 text-sm font-semibold">Read more →</Link>
          </Card>
        </li>
      ))}
    </ul>
  );
}

type Step = {
  who: string;
  where: "In the browser" | "CLI / API" | "Code";
  title: string;
  body: string;
  href?: string;
  cmd?: string;
};

const STEPS_TO_USE: Step[] = [
  {
    who: "Anyone",
    where: "In the browser",
    title: "Read a verdict",
    body: "Open the latest release, then a component's run, then a failing check, then the failing case with its reason and raw evidence.",
    href: "/releases",
  },
  {
    who: "Reviewer",
    where: "In the browser",
    title: "Review and publish a test set",
    body: "Sign in, open Test sets, approve, edit or reject each drafted case, then publish. Publishing is refused while any case is unreviewed, and any edit becomes a new version.",
    href: "/testsets",
  },
  {
    who: "Anyone signed in",
    where: "In the browser",
    title: "Try the assistant",
    body: "Ask a policy, banking or income-estimate question. Every reply links to its trace: route, tool calls, citations and guardrail decisions.",
    href: "/playground",
  },
  {
    who: "Runner",
    where: "CLI / API",
    title: "Evaluate your application",
    body: "Point a plugin at your endpoint and a published test set; the exit code is the verdict (0 certified, 1 not). Not started from the browser: runs are long and spend LLM budget, so they need a runner key. CI certifies the live release after every deploy and daily.",
    cmd: "evalcore run --plugin chat --set chat/banking --target https://your-endpoint/v1",
  },
  {
    who: "Release owner",
    where: "CLI / API",
    title: "Certify a whole release",
    body: "A manifest lists components; the release is certified only if every required component is.",
    cmd: "evalcore release --manifest releases/release.yaml",
  },
  {
    who: "Developer",
    where: "Code",
    title: "Add a new kind of application",
    body: "Write a connector (how to call it) and checks (what to judge), then register one entry point and a thresholds file. The core needs no change.",
    href: "/about/architecture",
  },
];

/** How to use the evaluator, by role, and where each step happens (browser, CLI/API, code). */
export function HowToUse() {
  return (
    <ol className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {STEPS_TO_USE.map((s, i) => (
        <li key={s.title}>
          <Card className="flex h-full flex-col gap-2">
            <p className="text-xs text-muted-fg uppercase">
              {i + 1}. {s.who} · <span className={s.where === "In the browser" ? "font-semibold text-link" : ""}>{s.where}</span>
            </p>
            <h3 className="font-semibold">{s.title}</h3>
            <p className="text-sm">{s.body}</p>
            {s.cmd ? (
              <code className="block rounded-md bg-muted px-2 py-1.5 text-xs break-all whitespace-pre-wrap">{s.cmd}</code>
            ) : null}
            {s.href ? <Link href={s.href} className="mt-auto pt-1 text-sm font-semibold">Open →</Link> : null}
          </Card>
        </li>
      ))}
    </ol>
  );
}
