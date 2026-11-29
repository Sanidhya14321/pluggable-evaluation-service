/** Display formatting only: no metric is computed here. */
import type { Status, Threshold } from "./schemas";

export function cn(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

/** A measured value for display: 3 significant digits, ms for latency-like checks. */
export function fmtValue(value: number, name = ""): string {
  if (name.endsWith("_ms")) return `${value.toFixed(value >= 100 ? 0 : 1)} ms`;
  if (Number.isInteger(value)) return value.toString();
  const abs = Math.abs(value);
  return abs !== 0 && (abs < 0.001 || abs >= 1e6) ? value.toExponential(2) : Number(value.toPrecision(3)).toString();
}

export function fmtCi(ci: [number, number], name = ""): string {
  return `${fmtValue(ci[0], name)} – ${fmtValue(ci[1], name)}`;
}

/** The threshold as written in the config, e.g. "≥ 0.85", "≤ 500 ms", "pass rate ≥ 100%". */
export function fmtThreshold(t: Threshold, name = ""): string | null {
  if (!t) return null;
  const bounds = (b: { min?: number | undefined; max?: number | undefined } | undefined) =>
    [
      ...(b?.min !== undefined ? [`≥ ${fmtValue(b.min, name)}`] : []),
      ...(b?.max !== undefined ? [`≤ ${fmtValue(b.max, name)}`] : []),
    ].join(" and ");
  const parts: string[] = [];
  if (bounds(t)) parts.push(bounds(t));
  if (t.min_pass_rate !== undefined) parts.push(`pass rate ≥ ${Math.round(t.min_pass_rate * 100)}%`);
  if (bounds(t.per_case)) parts.push(`(each case ${bounds(t.per_case)})`);
  return parts.length ? parts.join(" ") : null;
}

export function shortHash(h: string, n = 12): string {
  return h.slice(0, n);
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso.endsWith("Z") || /[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }) + " UTC";
}

export const STATUS_LABEL: Record<Status, string> = {
  pass: "Pass",
  fail: "Fail",
  na: "N/A",
  error: "Error",
};

/** Failures first (error, fail), then pass, N/A last: the API's own order, kept for sorting. */
export const STATUS_ORDER: Record<Status, number> = { error: 0, fail: 1, pass: 2, na: 3 };

export function setRef(name: string, version: number | string): string {
  return `${name}@v${version}`;
}

/** Path segment for a test-set name that may contain "/" (rag/policies). */
export function setSlug(name: string): string {
  return encodeURIComponent(name);
}
