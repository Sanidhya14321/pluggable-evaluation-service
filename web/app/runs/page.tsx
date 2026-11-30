import type { Metadata } from "next";
import Link from "next/link";

import { RunCert } from "@/components/release";
import { EmptyState } from "@/components/states";
import { PageHeader, cx } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtTime, setRef } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Runs" };

type Props = { searchParams: Promise<{ plugin?: string }> };

export default async function Runs({ searchParams }: Props) {
  const { plugin } = await searchParams;
  const all = await api.runs();
  const plugins = [...new Set(all.map((r) => r.plugin))].sort();
  const runs = plugin ? all.filter((r) => r.plugin === plugin) : all;
  return (
    <>
      <PageHeader title="Runs" kicker="Every evaluation run, newest first" />
      <nav aria-label="Filter by plugin" className="mb-4">
        <ul className="flex flex-wrap gap-2 text-sm">
          {[undefined, ...plugins].map((p) => (
            <li key={p ?? "all"}>
              <Link
                href={p ? `/runs?plugin=${encodeURIComponent(p)}` : "/runs"}
                aria-current={plugin === p ? "page" : undefined}
                className={cx(
                  "inline-block rounded-full border border-border px-3 py-1 text-fg no-underline hover:bg-muted",
                  plugin === p && "bg-muted font-semibold",
                )}
              >
                {p ?? "All plugins"}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      {runs.length === 0 ? (
        <EmptyState title="No runs match" />
      ) : (
        <div className="table-region rounded-xl border border-border">
          <table role="table" className="responsive-table w-full text-left text-sm">
            <caption className="sr-only">Runs</caption>
            <thead role="rowgroup" className="bg-muted text-xs text-muted-fg uppercase">
              <tr role="row">
                <th role="columnheader" scope="col" className="px-3 py-2">Verdict</th>
                <th role="columnheader" scope="col" className="px-3 py-2">Run</th>
                <th role="columnheader" scope="col" className="px-3 py-2">Plugin</th>
                <th role="columnheader" scope="col" className="px-3 py-2">Test set</th>
                <th role="columnheader" scope="col" className="px-3 py-2">Target version</th>
                <th role="columnheader" scope="col" className="px-3 py-2">Started</th>
              </tr>
            </thead>
            <tbody role="rowgroup" className="divide-y divide-border">
              {runs.map((r) => (
                <tr role="row" key={r.id}>
                  <td role="cell" data-label="Verdict" className="px-3 py-2"><RunCert certified={r.certified} /></td>
                  <td role="cell" data-label="Run" className="px-3 py-2 font-mono"><Link href={`/runs/${r.id}`}>{r.id}</Link></td>
                  <td role="cell" data-label="Plugin" className="px-3 py-2">{r.plugin}</td>
                  <td role="cell" data-label="Test set" className="px-3 py-2 font-mono break-all">{setRef(r.testset_name, r.testset_version)}</td>
                  <td role="cell" data-label="Target version" data-wide className="px-3 py-2 break-all">{r.target_version ?? <span className="text-muted-fg italic">not given</span>}</td>
                  <td role="cell" data-label="Started" className="px-3 py-2 whitespace-nowrap">{fmtTime(r.started_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
