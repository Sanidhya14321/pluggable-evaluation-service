import { render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it, vi } from "vitest";

import { MetaReport } from "@/lib/schemas";

const committed = JSON.parse(readFileSync(resolve(__dirname, "../../conformance/meta/report.json"), "utf8"));
const evaluatorAccuracy = vi.fn();
vi.mock("@/lib/api", () => ({ api: { evaluatorAccuracy: () => evaluatorAccuracy() } }));

const { EvaluatorAccuracy } = await import("@/components/evaluator-accuracy");

describe("evaluator accuracy", () => {
  it("the committed Python report matches the frontend schema", () => {
    const r = MetaReport.parse(committed);
    expect(r.plugins.map((p) => p.plugin)).toEqual(expect.arrayContaining(["rag", "ml"]));
  });

  it("shows k/n with the rate, and 'not measured' (never 0%) when n = 0", async () => {
    evaluatorAccuracy.mockResolvedValue({ report: MetaReport.parse(committed) });
    render(await EvaluatorAccuracy());
    expect(screen.getByText("RAG bot checks (Option A)")).toBeInTheDocument();
    // ML has no N/A expectations in its scenarios: the tile must say so, not show 0%
    expect(screen.getAllByText("not measured").length).toBeGreaterThan(0);
    expect(screen.queryByText("0%")).toBeNull();
    expect(screen.getByText("Not measured by this benchmark")).toBeInTheDocument();
  });

  it("an empty state when no report is published", async () => {
    evaluatorAccuracy.mockResolvedValue({ report: null });
    render(await EvaluatorAccuracy());
    expect(screen.getByText(/No evaluator-accuracy report published yet/)).toBeInTheDocument();
  });
});
