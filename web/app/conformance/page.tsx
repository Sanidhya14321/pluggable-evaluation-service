import type { Metadata } from "next";
import Link from "next/link";

import { RuleBadge, ScoreLine } from "@/components/conformance";
import { EmptyState } from "@/components/states";
import { Card, Facts, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtTime, shortHash } from "@/lib/format";
import type { ConfRule } from "@/lib/schemas";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "Conformance",
  description: "Every requirement of the brief as a machine-checked rule, with evidence and history.",
};

function byArea(rules: ConfRule[]): [string, ConfRule[]][] {
  const groups = new Map<string, ConfRule[]>();
  for (const r of rules) groups.set(r.area, [...(groups.get(r.area) ?? []), r]);
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}

export default async function Conformance() {
  const [{ report }, { runs }] = await Promise.all([api.conformance(), api.conformanceHistory()]);
  return (
    <>
      <PageHeader title="Conformance" kicker="The brief as a rulebook: one rule per requirement, checked by code" />
      {report === null ? (
        <EmptyState title="No conformance check stored yet">
          Run <code>conformance check --base-url …</code>; its result is stored and shown here.
        </EmptyState>
      ) : (
        <div className="flex flex-col gap-6">
          <Card className="flex flex-col gap-3">
            <ScoreLine
              passed={report.summary.PASS}
              total={report.summary.total}
              mustPassed={report.summary.must_passed}
              mustTotal={report.summary.must_total}
            />
            <Facts
              items={[
                ["Checked", fmtTime(report.at)],
                ["Against", report.local ? "local stack" : (report.bases.web ?? report.bases.api ?? "—")],
                ["Git", report.git_sha ? <code key="sha">{shortHash(report.git_sha, 10)}</code> : "—"],
                ["Exit code", `${report.exit_code} (${report.exit_code === 0 ? "every must rule passes" : "a must rule does not pass"})`],
                ["Not passing", `FAIL ${report.summary.FAIL} · ERROR ${report.summary.ERROR} · manual pending ${report.summary["MANUAL-PENDING"]}`],
              ]}
            />
          </Card>
          {byArea(report.rules).map(([area, rules]) => (
            <section key={area} aria-labelledby={`area-${area}`}>
              <h2 id={`area-${area}`} className="mb-2 font-mono text-sm font-semibold">{area}</h2>
              <div className="overflow-x-auto rounded-lg border border-border">
                <table className="w-full text-left text-sm">
                  <caption className="sr-only">Rules in {area}</caption>
                  <thead className="bg-muted text-xs text-muted-fg uppercase">
                    <tr>
                      <th scope="col" className="px-3 py-2">Status</th>
                      <th scope="col" className="px-3 py-2">Rule</th>
                      <th scope="col" className="px-3 py-2">Requirement</th>
                      <th scope="col" className="px-3 py-2">Why not passing</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {rules.map((r) => (
                      <tr key={r.id}>
                        <td className="px-3 py-2"><RuleBadge status={r.status} /></td>
                        <td className="px-3 py-2 font-mono whitespace-nowrap">
                          <Link href={`/conformance/${r.id}`}>{r.id}</Link>
                          <span className="ml-1 text-xs text-muted-fg">{r.severity}</span>
                        </td>
                        <td className="px-3 py-2">{r.requirement}</td>
                        <td className="px-3 py-2 break-words text-muted-fg">{r.status === "PASS" ? "" : r.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ))}
        </div>
      )}
      <section aria-labelledby="history" className="mt-8">
        <h2 id="history" className="mb-2 font-semibold">History</h2>
        {runs.length === 0 ? (
          <EmptyState title="No stored checks yet" />
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full text-left text-sm">
              <caption className="sr-only">Conformance checks over time</caption>
              <thead className="bg-muted text-xs text-muted-fg uppercase">
                <tr>
                  <th scope="col" className="px-3 py-2">Checked</th>
                  <th scope="col" className="px-3 py-2">Rules passing</th>
                  <th scope="col" className="px-3 py-2">Must passing</th>
                  <th scope="col" className="px-3 py-2">Exit</th>
                  <th scope="col" className="px-3 py-2">Against</th>
                  <th scope="col" className="px-3 py-2">Git / CI</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {runs.map((h) => (
                  <tr key={h.id}>
                    <td className="px-3 py-2 whitespace-nowrap">{fmtTime(h.at)}</td>
                    <td className="px-3 py-2 tabular-nums">{h.passed} / {h.total}</td>
                    <td className="px-3 py-2 tabular-nums">{h.must_passed} / {h.must_total}</td>
                    <td className="px-3 py-2 tabular-nums">{h.exit_code}</td>
                    <td className="px-3 py-2">{h.local ? "local" : "live"}</td>
                    <td className="px-3 py-2 font-mono">
                      {h.git_sha ? shortHash(h.git_sha, 8) : "—"}
                      {h.ci_url ? (
                        <>
                          {" · "}
                          <a href={h.ci_url} rel="noreferrer">CI run</a>
                        </>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
