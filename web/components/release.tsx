import { ShieldAlert, ShieldCheck } from "lucide-react";
import Link from "next/link";

import { fmtTime } from "@/lib/format";
import type { Component } from "@/lib/schemas";
import { Checksum } from "./client-bits";
import { StatusBadge } from "./honesty";
import { Card, Muted, cx } from "./ui/primitives";

export function CertBadge({ certified, error }: { certified: boolean; error?: string | undefined }) {
  if (error) return <StatusBadge status="error" />;
  const Icon = certified ? ShieldCheck : ShieldAlert;
  return (
    <span
      className={cx(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold whitespace-nowrap",
        certified ? "bg-pass-bg text-pass-fg" : "bg-fail-bg text-fail-fg",
      )}
    >
      <Icon aria-hidden="true" className="size-3.5" />
      {certified ? "Certified" : "Not certified"}
    </span>
  );
}

/** A run's verdict; an unfinished run (certified null) is said to be unfinished, not failed. */
export function RunCert({ certified }: { certified: boolean | null }) {
  if (certified === null) return <span className="text-xs text-muted-fg italic">unfinished</span>;
  return <CertBadge certified={certified} />;
}

/** One component of a release; its failing checks link straight to the check (click 1). */
export function ComponentRow({ c }: { c: Component }) {
  return (
    <Card className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-semibold">{c.name}</h3>
        <CertBadge certified={c.certified} error={c.error} />
        <Muted>
          {c.required ? "required" : "optional, never blocks"} · plugin {c.plugin}
          {c.reused ? " · reused an identical earlier run" : ""}
        </Muted>
      </div>
      <dl className="grid grid-cols-1 gap-x-6 gap-y-1 text-sm sm:grid-cols-3">
        <div>
          <dt className="text-muted-fg">Test set</dt>
          <dd className="font-mono break-all">{c.set}</dd>
        </div>
        <div>
          <dt className="text-muted-fg">Checksum</dt>
          <dd>{c.run ? <Checksum value={c.run.testset_checksum} /> : <Muted>no run</Muted>}</dd>
        </div>
        <div>
          <dt className="text-muted-fg">Run</dt>
          <dd>
            {c.run_id ? (
              <Link href={`/runs/${c.run_id}`} className="font-mono">
                {c.run_id}
              </Link>
            ) : (
              <Muted>none</Muted>
            )}
            {c.run ? <span className="block text-xs text-muted-fg">{fmtTime(c.run.started_at)}</span> : null}
          </dd>
        </div>
      </dl>
      {c.decision_reason ? <p className="text-sm break-words">{c.decision_reason}</p> : null}
      {c.failing_checks.length > 0 && c.run_id ? (
        <div>
          <h4 className="mb-1 text-sm font-medium">Failing checks</h4>
          <ul className="flex flex-wrap gap-2">
            {c.failing_checks.map((f) => (
              <li key={f.name}>
                <Link
                  href={`/runs/${c.run_id}/checks/${encodeURIComponent(f.name)}`}
                  className="inline-flex items-center gap-2 rounded-md border border-border px-2 py-1 text-sm no-underline hover:bg-muted"
                >
                  <StatusBadge status={f.status} />
                  <span className="font-mono text-fg">{f.name}</span>
                  {!f.required ? <span className="text-xs text-muted-fg">(reported)</span> : null}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </Card>
  );
}
