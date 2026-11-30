import type { Metadata } from "next";
import Link from "next/link";

import { RuleBadge } from "@/components/conformance";
import { Card, Facts, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtTime, shortHash } from "@/lib/format";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ rule: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: `Conformance ${(await params).rule}` };
}

export default async function RulePage({ params }: Props) {
  const { rule: id } = await params;
  const d = await api.conformanceRule(id);
  const r = d.rule;
  return (
    <>
      <p className="mb-2 text-sm"><Link href="/conformance">← Conformance</Link></p>
      <PageHeader title={`${r.id}: ${r.requirement}`} kicker={`${r.area} · ${r.severity}`}>
        <RuleBadge status={r.status} />
      </PageHeader>
      <Card className="mb-6">
        <Facts
          items={[
            ["Checked", fmtTime(d.at)],
            ["Report", <code key="r">{d.report_id}</code>],
            ["Git", d.git_sha ? <code key="g">{shortHash(d.git_sha, 10)}</code> : "—"],
          ]}
        />
      </Card>
      <h2 className="mb-2 font-semibold">Checks (all must pass)</h2>
      <ol className="mb-8 flex flex-col gap-3">
        {r.checks.map((c, i) => (
          <li key={i}>
            <Card className="flex flex-col gap-2">
              <p className="flex flex-wrap items-center gap-2 text-sm">
                <span className="font-mono font-semibold">{c.type}</span>
                <span className="text-muted-fg">→ {c.status === "pending" ? "manual pending" : c.status}</span>
              </p>
              <p className="text-sm break-words">{c.reason}</p>
              {c.evidence ? (
                <details>
                  <summary className="cursor-pointer text-sm">Raw evidence</summary>
                  <pre className="mt-2 max-h-96 overflow-auto rounded bg-muted p-3 text-xs whitespace-pre-wrap">{c.evidence}</pre>
                </details>
              ) : null}
            </Card>
          </li>
        ))}
      </ol>
      <h2 className="mb-2 font-semibold">Over time</h2>
      <ul className="flex flex-col gap-1 text-sm">
        {d.history.map((h) => (
          <li key={h.run_id} className="flex flex-wrap items-center gap-2">
            <span className="whitespace-nowrap">{fmtTime(h.at)}</span>
            <RuleBadge status={h.status} />
            {h.status === "PASS" ? null : <span className="break-words text-muted-fg">{h.reason}</span>}
          </li>
        ))}
      </ul>
    </>
  );
}
