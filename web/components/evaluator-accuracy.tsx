/**
 * How accurate the evaluator itself is, from GET /meta/evaluator (conformance/meta/report.json,
 * a seeded fault-injection benchmark rebuilt byte-identically in CI). Every number is a k/n
 * from that report, shown with its n, its 95% CI and the low-confidence flag; a rate with
 * n = 0 says "not measured", never 0%. What the benchmark does not cover is listed with it.
 */
import { LowConfidencePill } from "@/components/honesty";
import { safe } from "@/components/landing";
import { Card, Muted } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { MetaPlugin, MetaRate } from "@/lib/schemas";

const LABEL: Record<string, string> = {
  rag: "RAG bot checks (Option A)",
  chat: "Chatbot checks (Option B)",
  ml: "ML classifier checks (Option C)",
};

const asPct = (x: number) => `${(x * 100).toFixed(x === 1 || x === 0 ? 0 : 1)}%`;

function pct(r: MetaRate): string {
  return r.value === null ? "not measured" : asPct(r.value);
}

function ciText(r: MetaRate): string | null {
  if (!r.ci || r.value === null) return null;
  const how = r.ci_method === "clopper-pearson" ? "exact" : "bootstrap";
  return `95% CI ${asPct(r.ci[0])}–${asPct(r.ci[1])} (${how})`;
}

function Tile({ title, hint, r }: { title: string; hint: string; r: MetaRate }) {
  return (
    <div className="grid content-start gap-1 rounded-lg border border-border bg-bg p-3">
      <p className="text-xs text-muted-fg uppercase">{title}</p>
      <p className={r.value === null ? "text-base text-muted-fg" : "text-2xl font-semibold tabular-nums"}>{pct(r)}</p>
      <p className="text-xs text-muted-fg tabular-nums">
        {r.k}/{r.n} {hint}
      </p>
      {ciText(r) ? <p className="text-xs text-muted-fg tabular-nums">{ciText(r)}</p> : null}
      {r.n > 0 ? <LowConfidencePill on={r.low_confidence} /> : null}
    </div>
  );
}

function Cell({ r }: { r: MetaRate }) {
  if (r.n === 0) return <Muted className="text-xs">—</Muted>;
  return (
    <span className={r.k === r.n ? "tabular-nums" : "font-semibold text-fail-fg tabular-nums"}>
      {r.k}/{r.n}
    </span>
  );
}

function PluginCard({ p }: { p: MetaPlugin }) {
  const misses = p.overall.false_passes + p.overall.false_alarms;
  return (
    <Card className="grid gap-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-semibold">{LABEL[p.plugin] ?? p.plugin}</h3>
        <p className="font-mono text-xs text-muted-fg">{p.testset} · {p.cases} cases · {p.scenarios.length} scenarios</p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Tile title="Faults caught" hint="injected defects flagged" r={p.overall.sensitivity} />
        <Tile title="Clean verdicts kept" hint="correct answers passed" r={p.overall.specificity} />
        <Tile title="N/A when it can't apply" hint="said N/A, not 0" r={p.overall.na_accuracy} />
        <Tile title="Certification decisions" hint="scenarios decided right" r={p.decision_accuracy} />
      </div>
      <p className="text-sm">
        {misses === 0 ? (
          <>No false passes and no false alarms in {p.overall.agreement.n.toLocaleString()} scored verdicts.</>
        ) : (
          <span className="text-fail-fg">
            {p.overall.false_passes} false passes and {p.overall.false_alarms} false alarms in {p.overall.agreement.n.toLocaleString()} scored verdicts.
          </span>
        )}
      </p>
      <details className="group rounded-lg border border-border">
        <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Per check and per scenario</summary>
        <div className="grid gap-4 border-t border-border p-3">
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full text-sm">
              <caption className="sr-only">{p.plugin}: accuracy of each check</caption>
              <thead className="bg-muted text-left text-xs text-muted-fg uppercase">
                <tr>
                  <th scope="col" className="px-3 py-2">Check</th>
                  <th scope="col" className="px-3 py-2">Level</th>
                  <th scope="col" className="px-3 py-2">Faults caught</th>
                  <th scope="col" className="px-3 py-2">Clean kept</th>
                  <th scope="col" className="px-3 py-2">N/A right</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {p.checks.map((c) => (
                  <tr key={`${c.level}:${c.check}`}>
                    <th scope="row" className="px-3 py-2 text-left font-mono text-xs font-medium break-all">{c.check}</th>
                    <td className="px-3 py-2 text-xs text-muted-fg">{c.level}</td>
                    <td className="px-3 py-2"><Cell r={c.sensitivity} /></td>
                    <td className="px-3 py-2"><Cell r={c.specificity} /></td>
                    <td className="px-3 py-2"><Cell r={c.na_accuracy} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="grid gap-1.5 text-sm">
            {p.scenarios.map((s) => (
              <li key={s.scenario} className="flex flex-wrap gap-x-2">
                <span className="font-mono text-xs">{s.scenario}</span>
                <span className="text-muted-fg">{s.description}</span>
                <span className={s.certified_got === s.certified_expected ? "text-pass-fg" : "font-semibold text-fail-fg"}>
                  → {s.certified_got ? "certified" : "not certified"}
                  {s.certified_got === s.certified_expected ? " (as expected)" : " (WRONG)"}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </details>
    </Card>
  );
}

/** Home-page section: per plugin, how often the evaluator's verdicts match a known answer. */
export async function EvaluatorAccuracy() {
  const res = await safe(api.evaluatorAccuracy());
  if (res instanceof Error) return <Card><Muted>Evaluator accuracy unavailable: {res.message}</Muted></Card>;
  const r = res.report;
  if (!r) return <Card><Muted>No evaluator-accuracy report published yet (make meta-eval).</Muted></Card>;
  return (
    <div className="grid gap-4">
      <p className="max-w-3xl text-sm text-muted-fg">
        We test the tester. Each scenario is a synthetic target that answers the real published cases either correctly or with
        one known, injected defect, such as a retriever that misses the gold document, an unanswerable question answered, a
        miscalibrated or biased model, or a slow target. Each expected verdict is fixed in advance. The real checks,
        thresholds and runner then judge it, and we count how often they agree ({r.verdicts_scored.toLocaleString()} verdicts,
        seed {r.seed}).
      </p>
      <div className="grid gap-4">
        {r.plugins.map((p) => <PluginCard key={p.plugin} p={p} />)}
      </div>
      <Card className="grid gap-2 text-sm">
        <h3 className="font-semibold">Not measured by this benchmark</h3>
        <ul className="ml-4 list-disc space-y-1 text-muted-fg">
          {r.not_measured.map((m) => <li key={m.what}><span className="text-fg">{m.what}</span>: {m.why}.</li>)}
        </ul>
        <p className="text-xs text-muted-fg">
          A perfect score here means the checks do what they are specified to do on these defects. It does not say the
          defects cover everything that can go wrong. A deliberately broken check is caught by the benchmark&apos;s own tests
          (<code>tests/conformance/test_meta.py</code>).
        </p>
      </Card>
    </div>
  );
}
