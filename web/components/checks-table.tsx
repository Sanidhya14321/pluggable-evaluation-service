import Link from "next/link";

import { STATUS_ORDER, cn } from "@/lib/format";
import type { CheckSummary, Status } from "@/lib/schemas";
import { CiBar, LowConfidencePill, StatusBadge, ThresholdText, ValueCell } from "./honesty";

export type SortKey = "status" | "name";

export function sortChecks(checks: CheckSummary[], sort: SortKey): CheckSummary[] {
  const byName = (a: CheckSummary, b: CheckSummary) => a.name.localeCompare(b.name);
  return [...checks].sort(
    sort === "name" ? byName : (a, b) => STATUS_ORDER[a.status] - STATUS_ORDER[b.status] || byName(a, b),
  );
}

function counts(c: CheckSummary): string {
  if (c.level !== "case") return "run-level";
  const k = c.counts;
  return `${k.pass ?? 0} pass · ${k.fail ?? 0} fail · ${k.error ?? 0} error · ${k.na ?? 0} N/A`;
}

/** The run's checks. CLICK 1: a check name opens the check with its failing cases. */
export function ChecksTable({
  runId,
  checks,
  sort,
  status,
}: {
  runId: string;
  checks: CheckSummary[];
  sort: SortKey;
  status: Status | undefined;
}) {
  const rows = sortChecks(status ? checks.filter((c) => c.status === status) : checks, sort);
  const q = (next: Record<string, string | undefined>) => {
    const p = new URLSearchParams();
    const merged = { sort, status, ...next };
    if (merged.sort && merged.sort !== "status") p.set("sort", merged.sort);
    if (merged.status) p.set("status", merged.status);
    const s = p.toString();
    return s ? `?${s}` : "?";
  };
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-muted-fg">Show:</span>
        {([undefined, "error", "fail", "pass", "na"] as const).map((s) => (
          <Link
            key={s ?? "all"}
            href={q({ status: s })}
            scroll={false}
            aria-current={status === s ? "true" : undefined}
            className={cn(
              "rounded-full border border-border px-2.5 py-0.5 text-fg no-underline hover:bg-muted",
              status === s && "bg-muted font-semibold",
            )}
          >
            {s === undefined ? "All" : s === "na" ? "N/A" : s[0]!.toUpperCase() + s.slice(1)}
          </Link>
        ))}
        <span className="ml-2 text-muted-fg">Sort:</span>
        <Link href={q({ sort: "status" })} scroll={false} aria-current={sort === "status" ? "true" : undefined} className={cn("text-fg", sort === "status" && "font-semibold")}>
          failures first
        </Link>
        <Link href={q({ sort: "name" })} scroll={false} aria-current={sort === "name" ? "true" : undefined} className={cn("text-fg", sort === "name" && "font-semibold")}>
          name
        </Link>
      </div>
      <div className="table-region rounded-xl border border-border">
        <table role="table" className="responsive-table w-full text-left text-sm">
          <caption className="sr-only">Checks in this run, {sort === "status" ? "failures first" : "by name"}</caption>
          <thead role="rowgroup" className="bg-muted text-xs text-muted-fg uppercase">
            <tr role="row">
              <th role="columnheader" scope="col" className="px-3 py-2">Status</th>
              <th role="columnheader" scope="col" className="px-3 py-2">Check</th>
              <th role="columnheader" scope="col" className="px-3 py-2">Value</th>
              <th role="columnheader" scope="col" className="px-3 py-2">95% CI vs threshold</th>
              <th role="columnheader" scope="col" className="px-3 py-2">Threshold</th>
              <th role="columnheader" scope="col" className="px-3 py-2">Cases</th>
            </tr>
          </thead>
          <tbody role="rowgroup" className="divide-y divide-border">
            {rows.length === 0 ? (
              <tr role="row">
                <td role="cell" data-wide colSpan={6} className="px-3 py-4 text-muted-fg">No checks with this status.</td>
              </tr>
            ) : (
              rows.map((c) => (
                <tr role="row" key={c.name} className="align-top">
                  <td role="cell" data-label="Status" className="px-3 py-2">
                    <StatusBadge status={c.status} />
                  </td>
                  <td role="cell" data-label="Check" className="px-3 py-2">
                    <Link href={`/runs/${runId}/checks/${encodeURIComponent(c.name)}`} className="font-mono font-medium">
                      {c.name}
                    </Link>
                    <div className="mt-1 flex flex-wrap gap-1">
                      <span className="text-xs text-muted-fg">{c.required ? "required" : "reported, never blocks"}</span>
                      <LowConfidencePill on={c.low_confidence} />
                    </div>
                  </td>
                  <td role="cell" data-label="Value" className="max-w-64 px-3 py-2">
                    <ValueCell status={c.status} value={c.value} name={c.name} reason={c.reason} />
                  </td>
                  <td role="cell" data-label="95% CI vs threshold" data-wide className="px-3 py-2">
                    {c.status === "na" ? (
                      <span className="text-xs text-muted-fg italic">not measured</span>
                    ) : (
                      <CiBar value={c.value} ci={c.ci} threshold={c.threshold} name={c.name} />
                    )}
                  </td>
                  <td role="cell" data-label="Threshold" className="px-3 py-2">
                    <ThresholdText threshold={c.threshold} name={c.name} />
                  </td>
                  <td role="cell" data-label="Cases" className="px-3 py-2 text-xs text-muted-fg">{counts(c)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
