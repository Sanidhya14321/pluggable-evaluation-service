import type { Metadata } from "next";
import Link from "next/link";

import { Checksum } from "@/components/client-bits";
import { StatusBadge } from "@/components/honesty";
import { EmptyState } from "@/components/states";
import { Card, Muted, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtTime, setSlug } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Test sets" };

type Props = { searchParams: Promise<{ published?: string }> };

export default async function TestSets({ searchParams }: Props) {
  const { published } = await searchParams;
  const sets = await api.catalog();
  const justPublished = published ? sets.find((s) => s.name === published) : undefined;
  return (
    <>
      <PageHeader title="Test sets" kicker="Published versions are frozen by checksum; any edit is a new version" />
      {justPublished?.versions[0] ? (
        <p role="status" className="mb-4 rounded-lg bg-pass-bg p-3 text-sm text-pass-fg">
          Published {justPublished.name}@v{justPublished.versions[0].version}: frozen with checksum{" "}
          <code>{justPublished.versions[0].checksum?.slice(0, 12)}</code>.
        </p>
      ) : null}
      {sets.length === 0 ? (
        <EmptyState title="No test sets found" />
      ) : (
        <ul className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {sets.map((s) => (
            <li key={s.name}>
              <Card className="flex h-full flex-col gap-4">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                  <h2 className="min-w-0 font-mono text-base font-semibold wrap-anywhere">{s.name}</h2>
                  {s.versions[0] ? <span className="rounded-md bg-muted px-2 py-0.5 text-xs font-medium text-muted-fg">{s.versions[0].plugin}</span> : null}
                  {s.draft ? (
                    <Link
                      href={`/testsets/${setSlug(s.name)}/review`}
                      className="inline-flex min-h-10 items-center rounded-lg border border-border px-3 py-2 text-sm font-semibold no-underline hover:bg-muted sm:ml-auto"
                    >
                      Review draft: {s.draft.counts.unreviewed} of {s.draft.counts.cases} unreviewed →
                    </Link>
                  ) : (
                    <span className="ml-auto text-sm text-muted-fg">no draft</span>
                  )}
                </div>
                {s.versions.length === 0 ? (
                  <Muted>Never published.</Muted>
                ) : (
                  <div className="table-region testset-versions rounded-lg border border-border">
                    <table role="table" className="responsive-table w-full text-left text-sm">
                      <caption className="sr-only">Version history of {s.name}</caption>
                      <thead role="rowgroup" className="bg-muted text-xs text-muted-fg uppercase">
                        <tr role="row">
                          <th role="columnheader" scope="col" className="px-3 py-2">Version</th>
                          <th role="columnheader" scope="col" className="px-3 py-2">Checksum</th>
                          <th role="columnheader" scope="col" className="px-3 py-2">Cases</th>
                          <th role="columnheader" scope="col" className="px-3 py-2">Published</th>
                        </tr>
                      </thead>
                      <tbody role="rowgroup" className="divide-y divide-border">
                        {s.versions.map((v, i) => (
                          <tr role="row" key={v.version}>
                            <td role="cell" data-label="Version" className="px-3 py-2 font-mono">
                              v{v.version}
                              {i === 0 ? <span className="ml-2 text-xs text-muted-fg">latest</span> : null}
                            </td>
                            <td role="cell" data-label="Checksum" className="px-3 py-2">
                              {v.error ? (
                                <span className="inline-flex items-center gap-2 text-error-fg">
                                  <StatusBadge status="error" />
                                  <span className="text-xs break-words">{v.error}</span>
                                </span>
                              ) : v.checksum ? (
                                <Checksum value={v.checksum} />
                              ) : (
                                <Muted>none</Muted>
                              )}
                            </td>
                            <td role="cell" data-label="Cases" className="px-3 py-2">{v.cases ?? <Muted>—</Muted>}</td>
                            <td role="cell" data-label="Published" className="px-3 py-2 whitespace-nowrap">{fmtTime(v.published_at)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
