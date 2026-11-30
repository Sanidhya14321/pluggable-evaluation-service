import type { Metadata } from "next";
import Link from "next/link";

import { ScoreLine } from "@/components/conformance";
import { EmptyState } from "@/components/states";
import { Card, Muted, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "Conformance to the brief",
  description: "Every requirement of the brief as a machine-checked rule; the latest result, live.",
};

export default async function AboutConformance() {
  const { report } = await api.conformance();
  const open = report?.rules.filter((r) => r.status !== "PASS" && r.severity === "must") ?? [];
  return (
    <>
      <PageHeader title="Conformance to the brief" kicker="“Does this match the assignment?” as a command, not a feeling" />
      <p>
        <code>conformance/rulebook.yaml</code> holds one rule per requirement of the brief. Each rule has checks of ten kinds:
        files and headings, forbidden patterns, tests and browser journeys, CLI exit codes, live HTTP, read-only database
        queries, test-set counts, stored runs, architecture diffs and dated manual confirmations. <code>conformance check</code>{" "}
        runs them all, stores the result, and exits 0 only if every &ldquo;must&rdquo; rule passes. A crashing check is an error,
        and a manual rule is pending, not passed.
      </p>
      {report === null ? (
        <EmptyState title="No conformance check stored yet" />
      ) : (
        <Card className="flex flex-col gap-3">
          <ScoreLine passed={report.summary.PASS} total={report.summary.total} mustPassed={report.summary.must_passed} mustTotal={report.summary.must_total} />
          <Muted>Checked {fmtTime(report.at)} · exit code {report.exit_code}</Muted>
          {open.length ? (
            <>
              <h2 className="text-base">Must rules not passing ({open.length})</h2>
              <ul>
                {open.slice(0, 12).map((r) => (
                  <li key={r.id}>
                    <Link href={`/conformance/${r.id}`} className="font-mono">{r.id}</Link> {r.requirement}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
          <Link href="/conformance">Every rule, with evidence and history →</Link>
        </Card>
      )}
    </>
  );
}
