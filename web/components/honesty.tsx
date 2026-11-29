/**
 * The honesty rules, as components:
 * - status is icon + text + colour (never colour alone); error looks like a failure;
 * - N/A renders as "N/A" with its reason in muted text, never as 0 or an empty cell;
 * - the 95% CI and the low-confidence flag are always visible next to the value;
 * - numbers come from the API as they are; nothing here computes a metric.
 */
import { AlertTriangle, CheckCircle2, CircleSlash, OctagonX, ShieldAlert, ShieldCheck } from "lucide-react";

import { STATUS_LABEL, fmtCi, fmtThreshold, fmtValue } from "@/lib/format";
import type { Status, Threshold } from "@/lib/schemas";
import { cx } from "./ui/primitives";

const STATUS_STYLE: Record<Status, string> = {
  pass: "bg-pass-bg text-pass-fg border-transparent",
  fail: "bg-fail-bg text-fail-fg border-transparent",
  error: "bg-error-bg text-error-fg border-transparent",
  na: "bg-na-bg text-na-fg border-dashed border-current",
};

const STATUS_ICON = { pass: CheckCircle2, fail: OctagonX, error: AlertTriangle, na: CircleSlash };

export function StatusBadge({ status, className }: { status: Status; className?: string }) {
  const Icon = STATUS_ICON[status];
  const label = status === "error" ? "Error (counts as fail)" : STATUS_LABEL[status];
  return (
    <span
      className={cx(
        "inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold whitespace-nowrap",
        STATUS_STYLE[status],
        className,
      )}
      data-status={status}
    >
      <Icon aria-hidden="true" className="size-3.5" />
      {label}
    </span>
  );
}

export function CertifiedBanner({ certified, reason, what }: { certified: boolean; reason: string; what: string }) {
  const Icon = certified ? ShieldCheck : ShieldAlert;
  return (
    <div
      role="status"
      className={cx(
        "flex items-start gap-3 rounded-lg p-4",
        certified ? "bg-pass-bg text-pass-fg" : "bg-fail-bg text-fail-fg",
      )}
    >
      <Icon aria-hidden="true" className="mt-0.5 size-6 shrink-0" />
      <div className="min-w-0">
        <p className="text-lg font-semibold">
          {what} {certified ? "certified" : "not certified"}
        </p>
        <p className="text-sm break-words">{reason}</p>
      </div>
    </div>
  );
}

export function LowConfidencePill({ on }: { on: boolean }) {
  if (!on) return null;
  return (
    <span
      className="inline-flex items-center gap-1 rounded-full bg-warn-bg px-2 py-0.5 text-xs font-medium whitespace-nowrap text-warn-fg"
      title="n < 30, or the 95% CI straddles the threshold"
    >
      <AlertTriangle aria-hidden="true" className="size-3" />
      Low confidence
    </span>
  );
}

/** A value, or for N/A/error the reason it has none. Never renders 0 for "not measured". */
export function ValueCell({
  status,
  value,
  name,
  reason,
}: {
  status: Status;
  value: number | null;
  name: string;
  reason: string;
}) {
  if (status === "na") return <span className="text-sm text-muted-fg italic">N/A — {reason}</span>;
  if (value === null) {
    return <span className="text-sm text-muted-fg italic">{status === "error" ? "no value (errored)" : "no value"}</span>;
  }
  return <span className="font-mono text-sm tabular-nums">{fmtValue(value, name)}</span>;
}

/** Where the threshold sits on the value axis: min, max, or a case-level pass-rate floor. */
function thresholdMarks(t: Threshold): number[] {
  if (!t) return [];
  return [t.min, t.max, t.min_pass_rate].filter((x): x is number => x !== undefined);
}

/**
 * The 95% CI as a small range bar, the point value as a dot, the threshold as a red tick.
 * Purely positional: the domain is just wide enough to show all of them.
 */
export function CiBar({
  value,
  ci,
  threshold,
  name,
}: {
  value: number | null;
  ci: [number, number] | null;
  threshold: Threshold;
  name: string;
}) {
  const marks = thresholdMarks(threshold);
  const pts = [...(ci ?? []), ...(value !== null ? [value] : []), ...marks];
  if (value === null || pts.length < 2) {
    return <span className="text-xs text-muted-fg">{ci ? "" : "no CI (single measurement)"}</span>;
  }
  let lo = Math.min(...pts);
  let hi = Math.max(...pts);
  const pad = (hi - lo || Math.abs(hi) || 1) * 0.15;
  lo -= pad;
  hi += pad;
  const x = (v: number) => `${(((v - lo) / (hi - lo)) * 100).toFixed(2)}%`;
  const label =
    `value ${fmtValue(value, name)}` +
    (ci ? `, 95% CI ${fmtCi(ci, name)}` : ", no CI") +
    (marks.length ? `, threshold ${fmtThreshold(threshold, name)}` : ", no threshold");
  return (
    <div className="flex min-w-32 flex-col gap-0.5">
      <div role="img" aria-label={label} className="relative h-4 w-full">
        <div className="absolute top-1/2 h-px w-full bg-border" />
        {ci ? (
          <div
            className="absolute top-1/2 h-1.5 -translate-y-1/2 rounded-full bg-[var(--chart-1)] opacity-40"
            style={{ left: x(ci[0]), width: `calc(${x(ci[1])} - ${x(ci[0])})` }}
          />
        ) : null}
        <div
          className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-[var(--chart-1)]"
          style={{ left: x(value) }}
        />
        {marks.map((m) => (
          <div
            key={m}
            className="absolute top-0 h-4 w-0.5 -translate-x-1/2 bg-[var(--chart-threshold)]"
            style={{ left: x(m) }}
          />
        ))}
      </div>
      <span className="font-mono text-[11px] text-muted-fg tabular-nums">
        {ci ? `CI ${fmtCi(ci, name)}` : "no CI"}
      </span>
    </div>
  );
}

export function ThresholdText({ threshold, name }: { threshold: Threshold; name: string }) {
  if (threshold === null) {
    return <span className="text-sm text-muted-fg italic" title="This run predates recorded thresholds">not recorded</span>;
  }
  const t = fmtThreshold(threshold, name);
  return t ? (
    <span className="font-mono text-sm whitespace-nowrap">{t}</span>
  ) : (
    <span className="text-sm text-muted-fg">pass / fail gate</span>
  );
}

export function SourceBadge({ source }: { source: string | null }) {
  const label = source === "llm" ? "LLM-drafted" : source === "human" ? "Human" : source === "dataset" ? "Dataset" : "Unknown source";
  return (
    <span className="inline-flex items-center rounded-md border border-border px-1.5 py-0.5 text-xs font-medium whitespace-nowrap">
      {label}
    </span>
  );
}
