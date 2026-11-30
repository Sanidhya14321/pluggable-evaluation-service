import { AlertTriangle } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { RunCert } from "@/components/release";
import { EmptyState } from "@/components/states";
import { Card, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtCi, fmtTime, fmtValue, shortHash } from "@/lib/format";
import type { ReleaseHistory } from "@/lib/schemas";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "Evaluation history",
  description: "Every release component over time: verdict, metrics with 95% CIs, the inputs each run used, and drift.",
};

type Comp = ReleaseHistory["components"][number];

/** Run-level metrics shown as columns: those every run of the component has (latency included). */
function keyMetrics(c: Comp): string[] {
  const names = c.runs.map((r) => new Set(Object.keys(r.metrics)));
  const common = names.length ? [...names[0]!].filter((n) => names.every((s) => s.has(n))) : [];
  return common.sort().slice(0, 6);
}

function Drift({ c }: { c: Comp }) {
  if (c.drift.length === 0) return <p className="text-sm text-muted-fg">No drift: no verdict flip and no metric outside the previous run&apos;s CI.</p>;
  return (
    <ul className="flex flex-col gap-2">
      {c.drift.map((f) => (
        <li key={f.run_id}>
          <Card className={f.reproducibility_failure ? "border-fail-fg" : ""}>
            <p className="flex flex-wrap items-center gap-2 text-sm font-semibold">
              {f.reproducibility_failure ? <AlertTriangle aria-hidden="true" className="size-4 text-fail-fg" /> : null}
              {f.reproducibility_failure ? "Reproducibility failure" : "Changed inputs"}
              {f.verdict ? <span className="font-normal">· {f.verdict}</span> : null}
            </p>
            <p className="text-sm">{f.reason}</p>
            <p className="text-xs text-muted-fg">
              <Link href={`/runs/${f.previous_run_id}`}>{f.previous_run_id}</Link> → <Link href={`/runs/${f.run_id}`}>{f.run_id}</Link> ·{" "}
              {f.moved.join("; ") || "metrics within the previous CI"}
            </p>
          </Card>
        </li>
      ))}
    </ul>
  );
}

export default async function History() {
  const { components } = await api.releaseHistory();
  return (
    <>
      <PageHeader title="Evaluation history" kicker="Release components over time: verdicts, metrics with 95% CIs, inputs, drift" />
      {components.length === 0 ? (
        <EmptyState title="No release recorded yet">History starts with the first stored release run.</EmptyState>
      ) : (
        <div className="flex flex-col gap-10">
          {components.map((c) => {
            const metrics = keyMetrics(c);
            return (
              <section key={c.name} aria-labelledby={`c-${c.name}`}>
                <h2 id={`c-${c.name}`} className="mb-1 text-lg font-semibold">
                  {c.name}
                </h2>
                <p className="mb-3 text-sm text-muted-fg">
                  {c.runs.length} distinct run{c.runs.length === 1 ? "" : "s"} · {c.drift.length} drift flag{c.drift.length === 1 ? "" : "s"}
                  {c.reproducibility_failures ? ` · ${c.reproducibility_failures} reproducibility failure(s)` : ""}
                </p>
                <div className="mb-3 table-region rounded-xl border border-border">
                  <table role="table" className="responsive-table w-full text-left text-sm">
                    <caption className="sr-only">{c.name}: runs over time, newest first</caption>
                    <thead role="rowgroup" className="bg-muted text-xs text-muted-fg uppercase">
                      <tr role="row">
                        <th role="columnheader" scope="col" className="px-3 py-2">Run</th>
                        <th role="columnheader" scope="col" className="px-3 py-2">Verdict</th>
                        {metrics.map((m) => (
                          <th role="columnheader" key={m} scope="col" className="px-3 py-2 font-mono normal-case">{m}</th>
                        ))}
                        <th role="columnheader" scope="col" className="px-3 py-2">Test set</th>
                        <th role="columnheader" scope="col" className="px-3 py-2">Target version</th>
                        <th role="columnheader" scope="col" className="px-3 py-2">Config</th>
                      </tr>
                    </thead>
                    <tbody role="rowgroup" className="divide-y divide-border">
                      {c.runs.map((r) => (
                        <tr role="row" key={r.run_id}>
                          <td role="cell" data-label="Run" className="px-3 py-2 whitespace-nowrap">
                            <Link href={`/runs/${r.run_id}`} className="font-mono">{r.run_id}</Link>
                            <div className="text-xs text-muted-fg">{fmtTime(r.at)}</div>
                          </td>
                          <td role="cell" data-label="Verdict" className="px-3 py-2"><RunCert certified={r.certified} /></td>
                          {metrics.map((m) => {
                            const v = r.metrics[m]!;
                            return (
                              <td role="cell" data-label={m} key={m} className="px-3 py-2 tabular-nums whitespace-nowrap">
                                {v.value === null ? <span className="text-muted-fg">{v.status === "na" ? "N/A" : "—"}</span> : fmtValue(v.value, m)}
                                {v.ci && v.ci[1] !== null ? <div className="text-xs text-muted-fg">{fmtCi([v.ci[0], v.ci[1]], m)}</div> : null}
                              </td>
                            );
                          })}
                          <td role="cell" data-label="Test set" className="px-3 py-2 font-mono text-xs">
                            {r.testset}
                            <div className="text-muted-fg">{shortHash(r.testset_checksum, 10)}</div>
                          </td>
                          <td role="cell" data-label="Target version" data-wide className="px-3 py-2 text-xs break-all">{r.target_version ?? "not given"}</td>
                          <td role="cell" data-label="Config" className="px-3 py-2 font-mono text-xs">
                            {shortHash(r.config_hash, 10)}
                            <div className="text-muted-fg">v{r.plugin_version}</div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Drift c={c} />
              </section>
            );
          })}
        </div>
      )}
    </>
  );
}
