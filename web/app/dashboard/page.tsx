import Link from "next/link";

import { About } from "@/components/about";
import { Checksum } from "@/components/client-bits";
import { CertifiedBanner } from "@/components/honesty";
import { CertBadge, RunCert } from "@/components/release";
import { EmptyState } from "@/components/states";
import { Card, Muted, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtTime, setRef } from "@/lib/format";

export const dynamic = "force-dynamic";

export const metadata = { title: "Dashboard" };

export default async function Dashboard() {
  const [releases, runs] = await Promise.all([api.releases(), api.runs()]);
  const latest = releases[0];
  return (
    <>
      <PageHeader title="Dashboard" kicker="Release verdicts and recent evaluations." />
      <h2 className="mb-3 text-lg font-semibold">Latest release</h2>
      {latest ? (
        <div className="flex flex-col gap-4">
          <CertifiedBanner certified={latest.certified} reason={latest.reason} what={`Release ${latest.name}`} />
          <p className="text-sm text-muted-fg">
            {fmtTime(latest.created_at)} · <Link href={`/releases/${latest.id}`}>open release {latest.id}</Link>
          </p>
          <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {latest.components.map((c) => (
              <li key={c.name}>
                <Card className="flex h-full flex-col gap-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="font-semibold">{c.name}</h3>
                    <CertBadge certified={c.certified} error={c.error} />
                  </div>
                  <p className="font-mono text-sm break-all">{c.set}</p>
                  <div className="text-sm">
                    {c.run ? <Checksum value={c.run.testset_checksum} /> : <Muted>no run recorded</Muted>}
                  </div>
                  <p className="text-sm text-muted-fg">Last run: {fmtTime(c.run?.started_at)}</p>
                  <p className="text-xs text-muted-fg">{c.required ? "Required" : "Optional (never blocks)"}</p>
                  {c.run_id ? (
                    <Link href={`/runs/${c.run_id}`} className="mt-auto text-sm">
                      Open run →
                    </Link>
                  ) : null}
                </Card>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <EmptyState title="No release recorded yet">
          <p>
            Certify the whole application with <code>evalcore release releases/local-full.yaml</code>. Individual runs
            are below.
          </p>
        </EmptyState>
      )}

      <section className="mt-8" aria-labelledby="recent">
        <h2 id="recent" className="mb-3 text-lg font-semibold">
          Recent runs
        </h2>
        {runs.length === 0 ? (
          <EmptyState title="No runs yet">
            <p>
              Start one with <code>evalcore run --plugin echo --set echo --target URL</code>.
            </p>
          </EmptyState>
        ) : (
          <ul className="flex flex-col divide-y divide-border rounded-lg border border-border">
            {runs.slice(0, 8).map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3">
                <RunCert certified={r.certified} />
                <Link href={`/runs/${r.id}`} className="font-mono text-sm">
                  {r.id}
                </Link>
                <span className="text-sm">{r.plugin}</span>
                <span className="font-mono text-sm break-all text-muted-fg">
                  {setRef(r.testset_name, r.testset_version)}
                </span>
                <span className="ml-auto text-xs text-muted-fg">{fmtTime(r.started_at)}</span>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-2 text-sm">
          <Link href="/runs">All runs →</Link>
        </p>
      </section>
      <div className="mt-10"><About /></div>
    </>
  );
}
