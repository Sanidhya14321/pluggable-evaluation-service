/** Every schema accepts a real evalcore response (fixtures saved from a local run). */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { z } from "zod";

import * as S from "@/lib/schemas";

const fx = (name: string): unknown => JSON.parse(readFileSync(join(__dirname, "fixtures", name), "utf8"));

describe("schemas accept real API responses", () => {
  it.each([
    ["release.json", S.Release],
    ["report-ml.json", S.Report],
    ["check-ml-groups.json", S.CheckView],
    ["check-ml-psi.json", S.CheckView],
    ["check-ml-ece.json", S.CheckView],
    ["check-latency.json", S.CheckView],
    ["check-rag-mrr.json", S.CheckView],
    ["case-rag.json", S.CaseDetail],
    ["case-chat.json", S.CaseDetail],
    ["catalog.json", z.array(S.CatalogEntry)],
    ["draft.json", S.Draft],
  ] as const)("%s", (file, schema) => {
    const out = (schema as z.ZodType).safeParse(fx(file));
    expect(out.success, out.success ? "" : z.prettifyError(out.error)).toBe(true);
  });
});

describe("structured evidence shapes", () => {
  it("ML checks carry the tables their reasons were written from", () => {
    expect(S.Groups.safeParse(S.CheckView.parse(fx("check-ml-groups.json")).data).success).toBe(true);
    expect(S.Psi.safeParse(S.CheckView.parse(fx("check-ml-psi.json")).data).success).toBe(true);
    expect(S.Reliability.safeParse(S.CheckView.parse(fx("check-ml-ece.json")).data).success).toBe(true);
  });

  it("latency carries samples plus the API's own p50/p95, and no mean", () => {
    const d = S.Distribution.parse(S.CheckView.parse(fx("check-latency.json")).data?.distribution);
    expect(d.samples.length).toBeGreaterThan(0);
    expect(d.p95).toBeGreaterThanOrEqual(d.p50);
    expect(Object.keys(d)).not.toContain("mean");
  });

  it("a run from before thresholds were recorded parses with threshold null", () => {
    const old = S.CheckView.parse(fx("check-rag-mrr.json"));
    expect(old.threshold).toBeNull();
  });

  it("a wrong shape is rejected, not rendered", () => {
    const bad = { ...(fx("report-ml.json") as object), checks: [{ name: "x", status: "maybe" }] };
    expect(S.Report.safeParse(bad).success).toBe(false);
  });
});
