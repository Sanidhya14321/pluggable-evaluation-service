/** Generic views: any plugin, any output. Untrusted values are rendered as text only. */
import { SamplesChart } from "@/components/charts";
import { ChartFigure } from "@/components/figure";
import { JsonPanel, TextBlock } from "@/components/text";
import { fmtValue } from "@/lib/format";
import { Distribution } from "@/lib/schemas";
import type { PluginViews } from "../types";

/** Latency / TTFT samples from the core's builtin checks (any plugin). */
export function DistributionEvidence({ check }: Parameters<NonNullable<PluginViews["CheckEvidence"]>>[0]) {
  const d = Distribution.safeParse(check.data?.distribution);
  if (!d.success) return null;
  const { samples, p50, p95, unit, n = samples.length, downsampled = false } = d.data;
  const name = check.name;
  return (
    <ChartFigure
      title={downsampled ? `${name}: ${samples.length} of ${n} samples, evenly spaced` : `${name}: every sample, sorted`}
      summary={`p50 ${fmtValue(p50, "_ms")}, p95 ${fmtValue(p95, "_ms")} over all ${n} samples` +
        (check.threshold?.max !== undefined ? `; threshold ≤ ${fmtValue(check.threshold.max, "_ms")}` : "")}
      chart={<SamplesChart samples={samples} p50={p50} p95={p95} unit={unit} threshold={check.threshold?.max} />}
      head={["#", `value (${unit})`]}
      rows={samples.map((v, i) => [i + 1, fmtValue(v)])}
    />
  );
}

export const generic: Required<PluginViews> = {
  CheckEvidence: DistributionEvidence,
  CaseEvidence: ({ ctx }) => (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
      <JsonPanel title="Input" value={ctx.input} open />
      <JsonPanel title="Expected" value={ctx.expected} open />
      {ctx.output_note ? (
        <p className="text-sm text-muted-fg italic md:col-span-2">{ctx.output_note}</p>
      ) : (
        <div className="md:col-span-2">
          <JsonPanel title="Output" value={ctx.output} />
        </div>
      )}
    </div>
  ),
  CaseOutput: ({ detail }) => {
    const out = detail.observation?.output;
    if (typeof out === "string") return <TextBlock text={out} />;
    return <JsonPanel title="Output" value={out ?? null} open />;
  },
};
