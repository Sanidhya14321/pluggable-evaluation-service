import type { Metadata } from "next";
import Link from "next/link";

import { CertBadge } from "@/components/release";
import { EmptyState } from "@/components/states";
import { PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Releases" };

export default async function Releases() {
  const releases = await api.releases();
  return (
    <>
      <PageHeader title="Releases" kicker="One verdict over every component of the application" />
      {releases.length === 0 ? (
        <EmptyState title="No release recorded yet">
          <p>
            Run <code>evalcore release releases/local-full.yaml</code>.
          </p>
        </EmptyState>
      ) : (
        <ul className="flex flex-col divide-y divide-border rounded-lg border border-border">
          {releases.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3">
              <CertBadge certified={r.certified} />
              <Link href={`/releases/${r.id}`} className="font-semibold">
                {r.name}
              </Link>
              <span className="font-mono text-xs text-muted-fg">{r.id}</span>
              <span className="text-sm text-muted-fg">{r.components.length} components</span>
              <span className="ml-auto text-xs text-muted-fg">{fmtTime(r.created_at)}</span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
