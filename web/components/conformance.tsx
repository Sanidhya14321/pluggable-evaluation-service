import { Hourglass } from "lucide-react";

import type { RuleStatus } from "@/lib/schemas";
import { StatusBadge } from "./honesty";

/** PASS / FAIL / ERROR reuse the run badges; a pending manual rule is neither pass nor N/A. */
export function RuleBadge({ status }: { status: RuleStatus }) {
  if (status === "MANUAL-PENDING") {
    return (
      <span
        className="inline-flex shrink-0 items-center gap-1 rounded-full border border-dashed border-current bg-na-bg px-2 py-0.5 text-xs font-semibold whitespace-nowrap text-na-fg"
        data-status="pending"
      >
        <Hourglass aria-hidden="true" className="size-3.5" />
        Manual pending (not a pass)
      </span>
    );
  }
  return <StatusBadge status={status === "PASS" ? "pass" : status === "FAIL" ? "fail" : "error"} />;
}

/** "41 / 90 rules pass" from the stored summary; never recomputed in the browser. */
export function ScoreLine({ passed, total, mustPassed, mustTotal }: { passed: number; total: number; mustPassed: number; mustTotal: number }) {
  return (
    <p className="text-sm">
      <strong className="text-lg tabular-nums">
        {passed} / {total}
      </strong>{" "}
      rules pass · <span className="tabular-nums">must {mustPassed} / {mustTotal}</span>
    </p>
  );
}
