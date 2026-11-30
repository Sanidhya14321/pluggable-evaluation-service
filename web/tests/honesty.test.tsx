/** The honesty rules, as rendered. */
import { render, screen } from "@testing-library/react";

import { sortChecks } from "@/components/checks-table";
import { CiBar, LowConfidencePill, StatusBadge, ThresholdText, ValueCell } from "@/components/honesty";
import { fmtThreshold, fmtValue } from "@/lib/format";
import type { CheckSummary } from "@/lib/schemas";

describe("low confidence is flagged, never hidden", () => {
  it("a low confidence check shows the flag with its rule", () => {
    render(<LowConfidencePill on />);
    const pill = screen.getByText("Low confidence");
    expect(pill.closest("span")).toHaveAttribute("title", "n < 30, or the 95% CI straddles the threshold");
  });
  it("a confident check shows no flag", () => {
    const { container } = render(<LowConfidencePill on={false} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("status is icon + text, never colour alone", () => {
  it.each([
    ["pass", "Pass"],
    ["fail", "Fail"],
    ["na", "N/A"],
    ["error", "Error (counts as fail)"],
  ] as const)("%s → %s with an icon", (status, label) => {
    const { container } = render(<StatusBadge status={status} />);
    expect(screen.getByText(label)).toBeInTheDocument();
    expect(container.querySelector("svg")).not.toBeNull();
  });
});

describe("N/A is never 0", () => {
  it("an N/A value renders its reason, not a number", () => {
    render(<ValueCell status="na" value={null} name="mrr" reason="unanswerable question" />);
    expect(screen.getByText("N/A — unanswerable question")).toBeInTheDocument();
    expect(screen.queryByText("0")).toBeNull();
  });

  it("an error has no value, and says so", () => {
    render(<ValueCell status="error" value={null} name="auc" reason="boom" />);
    expect(screen.getByText("no value (errored)")).toBeInTheDocument();
  });

  it("a measured 0 is still shown as 0", () => {
    render(<ValueCell status="pass" value={0} name="max_psi" reason="ok" />);
    expect(screen.getByText("0")).toBeInTheDocument();
  });

  it("an N/A check has no CI bar", () => {
    const { container } = render(<CiBar value={null} ci={null} threshold={{ max: 0.1 }} name="x" />);
    expect(container.querySelector('[role="img"]')).toBeNull();
  });
});

describe("CI and threshold are always visible", () => {
  it("the bar's accessible label carries value, CI and threshold", () => {
    render(<CiBar value={0.834} ci={[0.828, 0.839]} threshold={{ min: 0.85 }} name="accuracy" />);
    expect(screen.getByRole("img")).toHaveAccessibleName("value 0.834, 95% CI 0.828 – 0.839, threshold ≥ 0.85");
    expect(screen.getByText("CI 0.828 – 0.839")).toBeInTheDocument();
  });

  it("no CI is said, not hidden", () => {
    render(<CiBar value={10.2} ci={null} threshold={{ max: 0.1 }} name="psi_slices" />);
    expect(screen.getByRole("img")).toHaveAccessibleName(/no CI/);
  });

  it("an unrecorded threshold differs from a pass/fail gate", () => {
    const { rerender } = render(<ThresholdText threshold={null} name="x" />);
    expect(screen.getByText("not recorded")).toBeInTheDocument();
    rerender(<ThresholdText threshold={{}} name="x" />);
    expect(screen.getByText("pass / fail gate")).toBeInTheDocument();
  });
});

describe("formatting only", () => {
  it("latency is in ms and thresholds read as written", () => {
    expect(fmtValue(17.93, "latency_p95_ms")).toBe("17.9 ms");
    expect(fmtThreshold({ max: 500 }, "latency_p95_ms")).toBe("≤ 500 ms");
    expect(fmtThreshold({ min_pass_rate: 1 })).toBe("pass rate ≥ 100%");
    expect(fmtThreshold({ min: 0.8, max: 1 })).toBe("≥ 0.8 and ≤ 1");
    expect(fmtThreshold({ min_pass_rate: 1, per_case: { min: 0.6 } })).toBe("pass rate ≥ 100% (each case ≥ 0.6)");
  });

  it("a per-case bound is never drawn on the pass-rate axis", () => {
    render(<CiBar value={0.96} ci={[0.88, 1]} threshold={{ min_pass_rate: 1, per_case: { min: 0.6 } }} name="mrr" />);
    expect(screen.getByRole("img")).toHaveAccessibleName("value 0.96, 95% CI 0.88 – 1, threshold pass rate ≥ 100% (each case ≥ 0.6)");
    expect(document.querySelectorAll('[role="img"] > div.w-0\\.5')).toHaveLength(1);
  });

  it("failures sort first, N/A last", () => {
    const c = (name: string, status: CheckSummary["status"]) => ({ name, status }) as CheckSummary;
    const sorted = sortChecks([c("a", "na"), c("b", "pass"), c("c", "fail"), c("d", "error")], "status");
    expect(sorted.map((x) => x.status)).toEqual(["error", "fail", "pass", "na"]);
  });
});
