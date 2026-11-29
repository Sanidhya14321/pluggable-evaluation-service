import type { Metadata } from "next";
import Link from "next/link";

import { SourceBadge, StatusBadge, ValueCell } from "@/components/honesty";
import { viewsFor } from "@/components/plugins/registry";
import { JsonPanel } from "@/components/text";
import { Card, Muted, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { STATUS_ORDER, fmtValue } from "@/lib/format";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ id: string; case: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: `Case ${decodeURIComponent((await params).case)}` };
}

export default async function CasePage({ params }: Props) {
  const { id, case: raw } = await params;
  const caseId = decodeURIComponent(raw);
  const d = await api.case(id, caseId);
  const views = viewsFor(d.plugin);
  const verdicts = [...d.verdicts].sort((a, b) => STATUS_ORDER[a.status] - STATUS_ORDER[b.status]);
  const obs = d.observation;
  return (
    <>
      <nav aria-label="Breadcrumb" className="mb-2 text-sm">
        <Link href={`/runs/${id}`}>← Run {id}</Link>
      </nav>
      <PageHeader title={<span className="font-mono">{d.case_id}</span>} kicker={`${d.plugin} case`}>
        <div className="flex flex-wrap items-center gap-2">
          <SourceBadge source={d.source} />
          {obs?.latency_ms != null ? <Muted>latency {fmtValue(obs.latency_ms, "_ms")}</Muted> : null}
          {obs?.ttft_ms != null ? <Muted>TTFT {fmtValue(obs.ttft_ms, "_ms")}</Muted> : null}
        </div>
      </PageHeader>

      <section aria-labelledby="verdicts" className="mb-6">
        <h2 id="verdicts" className="mb-2 text-lg font-semibold">Verdicts, failures first</h2>
        <ul className="flex flex-col divide-y divide-border rounded-lg border border-border">
          {verdicts.map((v) => (
            <li key={v.check} className="flex flex-col gap-1 px-4 py-3 sm:flex-row sm:items-start sm:gap-3">
              <StatusBadge status={v.status} />
              <Link href={`/runs/${id}/checks/${encodeURIComponent(v.check)}`} className="font-mono text-sm font-medium sm:w-56 sm:shrink-0">
                {v.check}
              </Link>
              <div className="min-w-0 flex-1">
                <p className="text-sm break-words">{v.reason}</p>
                {v.value !== null ? (
                  <ValueCell status={v.status} value={v.value} name={v.check} reason={v.reason} />
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      </section>

      <div className="mb-6 grid grid-cols-1 gap-4 md:grid-cols-2">
        <JsonPanel title="Input" value={d.input} open />
        <JsonPanel title="Expected" value={d.expected} open />
      </div>

      <section aria-labelledby="actual" className="mb-6">
        <h2 id="actual" className="mb-2 text-lg font-semibold">Actual</h2>
        {obs === null ? (
          <Muted>No observation stored for this case.</Muted>
        ) : obs.error ? (
          <Card role="alert" className="border-error-fg">
            <StatusBadge status="error" /> <span className="text-sm break-words">{obs.error}</span>
          </Card>
        ) : (
          <views.CaseOutput detail={d} />
        )}
      </section>

      <JsonPanel title="Raw observation (JSON)" value={obs} />
    </>
  );
}
