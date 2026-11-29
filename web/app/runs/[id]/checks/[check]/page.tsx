import type { Metadata } from "next";
import Link from "next/link";

import { CiBar, LowConfidencePill, StatusBadge, ThresholdText, ValueCell } from "@/components/honesty";
import { viewsFor } from "@/components/plugins/registry";
import { EmptyState } from "@/components/states";
import { Card, Facts, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ id: string; check: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { check } = await params;
  return { title: decodeURIComponent(check) };
}

export default async function CheckPage({ params }: Props) {
  const { id, check: raw } = await params;
  const name = decodeURIComponent(raw);
  const chk = await api.check(id, name);
  const views = viewsFor(chk.plugin);
  const ctx = new Map(chk.context.map((c) => [c.case_id, c]));
  const caseFailing = chk.failing.filter((f) => f.case_id !== null);
  const k = chk.counts;
  return (
    <>
      <nav aria-label="Breadcrumb" className="mb-2 text-sm">
        <Link href={`/runs/${id}`}>← Run {id}</Link>
      </nav>
      <PageHeader title={<span className="font-mono">{chk.name}</span>} kicker={`${chk.plugin} · ${chk.level}-level check`}>
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={chk.status} />
          <span className="text-sm text-muted-fg">{chk.required ? "required" : "reported, never blocks"}</span>
          <LowConfidencePill on={chk.low_confidence} />
        </div>
      </PageHeader>
      <Card className="mb-6 flex flex-col gap-4">
        <p className="break-words">{chk.reason}</p>
        <Facts
          items={[
            ["Value", <ValueCell key="v" status={chk.status} value={chk.value} name={chk.name} reason="not applicable to any case" />],
            ["95% CI vs threshold", chk.status === "na" ? "not measured" : <CiBar key="c" value={chk.value} ci={chk.ci} threshold={chk.threshold} name={chk.name} />],
            ["Threshold", <ThresholdText key="t" threshold={chk.threshold} name={chk.name} />],
            ...(chk.level === "case"
              ? ([["Cases", `${k.pass ?? 0} pass, ${k.fail ?? 0} fail, ${k.error ?? 0} error, ${k.na ?? 0} N/A (excluded from the rate)`]] as [string, string][])
              : []),
          ]}
        />
      </Card>

      <views.CheckEvidence check={chk} />

      {chk.level === "case" ? (
        <section aria-labelledby="failing" className="mt-6">
          <h2 id="failing" className="mb-3 text-lg font-semibold">
            Failing cases ({caseFailing.length})
          </h2>
          {caseFailing.length === 0 ? (
            <EmptyState title="No failing cases" />
          ) : (
            <ul className="flex flex-col gap-4">
              {caseFailing.map((f) => {
                const c = ctx.get(f.case_id!);
                return (
                  <li key={f.case_id}>
                    <Card className="flex flex-col gap-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge status={f.status} />
                        <Link href={`/runs/${id}/cases/${encodeURIComponent(f.case_id!)}`} className="font-mono font-semibold">
                          {f.case_id}
                        </Link>
                        <span className="text-xs text-muted-fg">evidence {f.evidence}</span>
                      </div>
                      <p className="break-words">{f.reason}</p>
                      {c ? <views.CaseEvidence check={chk} ctx={c} /> : null}
                    </Card>
                  </li>
                );
              })}
            </ul>
          )}
          {chk.na.length ? (
            <section aria-labelledby="na" className="mt-6">
              <h2 id="na" className="mb-2 text-lg font-semibold">Not applicable ({chk.na.length})</h2>
              <ul className="flex flex-col divide-y divide-border rounded-lg border border-border">
                {chk.na.map((n) => (
                  <li key={n.case_id} className="flex flex-wrap items-center gap-2 px-4 py-2">
                    <StatusBadge status="na" />
                    <Link href={`/runs/${id}/cases/${encodeURIComponent(n.case_id ?? "")}`} className="font-mono text-sm">
                      {n.case_id}
                    </Link>
                    <span className="text-sm text-muted-fg italic">{n.reason}</span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </section>
      ) : null}
    </>
  );
}
