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
        <ul className="flex flex-col gap-4">
          {sets.map((s) => (
            <li key={s.name}>
              <Card className="flex flex-col gap-3">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="font-mono font-semibold break-all">{s.name}</h2>
                  {s.versions[0] ? <Muted>plugin {s.versions[0].plugin}</Muted> : null}
                  {s.draft ? (
                    <Link
                      href={`/testsets/${setSlug(s.name)}/review`}
                      className="ml-auto rounded-md border border-border px-2 py-1 text-sm no-underline hover:bg-muted"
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
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                      <caption className="sr-only">Version history of {s.name}</caption>
                      <thead className="text-xs text-muted-fg uppercase">
                        <tr>
                          <th scope="col" className="py-1 pr-4">Version</th>
                          <th scope="col" className="py-1 pr-4">Checksum</th>
                          <th scope="col" className="py-1 pr-4">Cases</th>
                          <th scope="col" className="py-1">Published</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {s.versions.map((v, i) => (
                          <tr key={v.version}>
                            <td className="py-1 pr-4 font-mono">
                              v{v.version}
                              {i === 0 ? <span className="ml-2 text-xs text-muted-fg">latest</span> : null}
                            </td>
                            <td className="py-1 pr-4">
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
                            <td className="py-1 pr-4">{v.cases ?? <Muted>—</Muted>}</td>
                            <td className="py-1 whitespace-nowrap">{fmtTime(v.published_at)}</td>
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
