import type { Metadata } from "next";

import { ChecksTable, type SortKey } from "@/components/checks-table";
import { Checksum } from "@/components/client-bits";
import { CertifiedBanner } from "@/components/honesty";
import { Card, Facts, Muted, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtTime, fmtValue, setRef } from "@/lib/format";
import { Status } from "@/lib/schemas";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ id: string }>; searchParams: Promise<{ sort?: string; status?: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: `Run ${(await params).id}` };
}

function Pct({ label, m }: { label: string; m: { p50: number; p95: number; n: number } | null | undefined }) {
  return (
    <Card className="flex flex-col gap-1">
      <h3 className="text-sm font-medium text-muted-fg">{label}</h3>
      {m ? (
        <p className="font-mono text-sm tabular-nums">
          p50 {fmtValue(m.p50, "_ms")} · p95 {fmtValue(m.p95, "_ms")} <Muted>(n={m.n})</Muted>
        </p>
      ) : (
        <Muted>N/A — the target did not report it</Muted>
      )}
    </Card>
  );
}

export default async function RunPage({ params, searchParams }: Props) {
  const { id } = await params;
  const sp = await searchParams;
  const rep = await api.report(id);
  const r = rep.run;
  const sort: SortKey = sp.sort === "name" ? "name" : "status";
  const status = Status.safeParse(sp.status).data;
  const models = rep.llm_model?.split(",").filter(Boolean) ?? [];
  return (
    <>
      <PageHeader title={`Run ${r.id}`} kicker={`${r.plugin} plugin v${r.plugin_version}`}>
        <CertifiedBanner certified={rep.certified} reason={rep.decision_reason} what="Run" />
      </PageHeader>
      <div className="mb-6 grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Facts
          items={[
            ["Plugin", `${r.plugin} v${r.plugin_version}`],
            ["Target", <span key="t" className="font-mono break-all">{r.target_url}</span>],
            ["Target version", r.target_version ?? <Muted key="v">not given</Muted>],
            [
              "Test set",
              <span key="s" className="flex flex-wrap items-center gap-2">
                <span className="font-mono">{setRef(r.testset_name, r.testset_version)}</span>
                <Checksum value={r.testset_checksum} />
              </span>,
            ],
            ["Seed", <span key="seed" className="font-mono">{r.seed}</span>],
            [
              "LLM models (evalcore)",
              models.length ? (
                <span key="m" className="font-mono">{models.join(", ")}</span>
              ) : (
                <Muted key="m">none called through evalcore&apos;s pinned client</Muted>
              ),
            ],
            ["Config hash", <Checksum key="c" value={r.config_hash} />],
            ["Started", fmtTime(r.started_at)],
            ["Finished", fmtTime(r.finished_at)],
          ]}
        />
        <div className="flex flex-col gap-3">
          <Pct label="Latency" m={rep.metrics.latency_ms} />
          <Pct label="Time to first token" m={rep.metrics.ttft_ms} />
        </div>
      </div>
      <h2 className="mb-3 text-lg font-semibold">Checks</h2>
      <ChecksTable runId={r.id} checks={rep.checks} sort={sort} status={status} />
    </>
  );
}
