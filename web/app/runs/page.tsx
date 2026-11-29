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
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Runs</caption>
            <thead className="bg-muted text-xs text-muted-fg uppercase">
              <tr>
                <th scope="col" className="px-3 py-2">Verdict</th>
                <th scope="col" className="px-3 py-2">Run</th>
                <th scope="col" className="px-3 py-2">Plugin</th>
                <th scope="col" className="px-3 py-2">Test set</th>
                <th scope="col" className="px-3 py-2">Target version</th>
                <th scope="col" className="px-3 py-2">Started</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {runs.map((r) => (
                <tr key={r.id}>
                  <td className="px-3 py-2"><RunCert certified={r.certified} /></td>
                  <td className="px-3 py-2 font-mono"><Link href={`/runs/${r.id}`}>{r.id}</Link></td>
                  <td className="px-3 py-2">{r.plugin}</td>
                  <td className="px-3 py-2 font-mono break-all">{setRef(r.testset_name, r.testset_version)}</td>
                  <td className="px-3 py-2 break-all">{r.target_version ?? <span className="text-muted-fg italic">not given</span>}</td>
                  <td className="px-3 py-2 whitespace-nowrap">{fmtTime(r.started_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
