import type { Metadata } from "next";

import { EmptyState } from "@/components/states";
import { PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtTime, shortHash } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "Quality",
  description: "Test-suite history from CI: pass rate per run and flaky tests (passed and failed on the same commit).",
};

function pct(rate: number | null): string {
  return rate === null ? "nothing judged" : `${(rate * 100).toFixed(1)}%`;
}

export default async function Quality() {
  const [{ runs }, { tests }] = await Promise.all([api.qualitySummary(), api.qualityFlaky()]);
  return (
    <>
      <PageHeader title="Quality" kicker="Test suites in CI: pass rate per run, and flaky tests" />
      <section aria-labelledby="flaky" className="mb-8">
        <h2 id="flaky" className="mb-2 font-semibold">Flaky tests</h2>
        <p className="mb-3 text-sm text-muted-fg">A test is flaky when it both passed and failed on the same commit (across CI runs or retries).</p>
        {tests.length === 0 ? (
          runs.length === 0 ? (
            <EmptyState title="No CI results stored yet" />
          ) : (
            <p className="text-sm">No flaky test in the stored history.</p>
          )
        ) : (
          <ul className="flex flex-col divide-y divide-border rounded-lg border border-border">
            {tests.map((t) => (
              <li key={`${t.suite}:${t.file}:${t.name}:${t.git_sha}`} className="px-4 py-3 text-sm">
                <p className="font-mono break-all">{t.file} › {t.name}</p>
                <p className="text-muted-fg">
                  {t.suite} · commit {shortHash(t.git_sha, 8)} · passed {t.passed}, failed {t.failed} ·{" "}
                  {t.ci_runs.map(([id, url], i) => (
                    <span key={id}>
                      {i ? ", " : ""}
                      {url ? <a href={url} rel="noreferrer">CI {id}</a> : `CI ${id}`}
                    </span>
                  ))}
                </p>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="runs">
        <h2 id="runs" className="mb-2 font-semibold">CI runs</h2>
        {runs.length === 0 ? (
          <EmptyState title="No CI results stored yet">CI stores pytest, vitest and Playwright results on every push to main.</EmptyState>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full text-left text-sm">
              <caption className="sr-only">Test results per CI run and suite</caption>
              <thead className="bg-muted text-xs text-muted-fg uppercase">
                <tr>
                  <th scope="col" className="px-3 py-2">When</th>
                  <th scope="col" className="px-3 py-2">Suite</th>
                  <th scope="col" className="px-3 py-2">Pass rate</th>
                  <th scope="col" className="px-3 py-2">Passed / failed / skipped</th>
                  <th scope="col" className="px-3 py-2">Commit / CI</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {runs.map((r) => (
                  <tr key={`${r.ci_run_id}:${r.suite}`}>
                    <td className="px-3 py-2 whitespace-nowrap">{fmtTime(r.run_at)}</td>
                    <td className="px-3 py-2">{r.suite}</td>
                    <td className="px-3 py-2 tabular-nums">{pct(r.pass_rate)}</td>
                    <td className="px-3 py-2 tabular-nums">{r.passed} / {r.failed} / {r.skipped}</td>
                    <td className="px-3 py-2 font-mono">
                      {shortHash(r.git_sha, 8)}
                      {r.ci_url ? (
                        <>
                          {" · "}
                          <a href={r.ci_url} rel="noreferrer">CI run</a>
                        </>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
