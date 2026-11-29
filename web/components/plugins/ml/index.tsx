/**
 * ML evidence from Verdict.data: reliability curve, per-group TPR / selection rate, PSI per
 * feature with its stable/moderate/major band. Picked by the shape of the data, not the check
 * name. Bands and labels come from the plugin; nothing is re-scored here.
 */
import { GroupBars, PsiBars, ReliabilityChart } from "@/components/charts";
import { ChartFigure } from "@/components/figure";
import { fmtValue } from "@/lib/format";
import { Groups, Psi, PsiSlices, Reliability, type CheckView } from "@/lib/schemas";
import { DistributionEvidence } from "../generic";
import type { PluginViews } from "../types";

const n3 = (x: number | null) => (x === null ? "N/A (no positives)" : fmtValue(x));

function BandLabel({ band }: { band: string }) {
  return <span className="font-sans">{band}</span>;
}

function PsiFigure({ title, rows, bands, threshold }: {
  title: string;
  rows: { feature: string; psi: number; band: string }[];
  bands: { name: string; below: number | null }[];
  threshold?: number | undefined;
}) {
  const edges = bands.map((b) => b.below).filter((b): b is number => b !== null);
  const legend = bands.map((b, i) => `${b.name} ${b.below === null ? `≥ ${edges[i - 1] ?? 0}` : `< ${b.below}`}`).join(", ");
  return (
    <ChartFigure
      title={title}
      summary={`Bands: ${legend}.` + (threshold !== undefined ? ` Gate: max ≤ ${threshold}.` : "")}
      chart={<PsiBars rows={rows} edges={edges} threshold={threshold} />}
      head={["feature", "PSI", "band"]}
      rows={rows.map((r) => [r.feature, fmtValue(r.psi), <BandLabel key="b" band={r.band} />])}
    />
  );
}

function MlEvidence({ check }: { check: CheckView }) {
  const data = check.data;
  if (!data) {
    return check.level === "run" && check.status !== "na" ? (
      <p className="text-sm text-muted-fg italic">
        No structured evidence was recorded for this run (runs before Part 6 store the reason text only).
      </p>
    ) : null;
  }
  const rel = Reliability.safeParse(data);
  if (rel.success) {
    const bins = rel.data.reliability;
    return (
      <ChartFigure
        title="Reliability curve"
        summary={`${bins.length} equal-frequency bins; dashed line = perfect calibration. Brier ${fmtValue(rel.data.brier)}.`}
        chart={<ReliabilityChart bins={bins} />}
        head={["mean predicted", "observed rate", "rows"]}
        rows={bins.map((b) => [fmtValue(b.predicted), fmtValue(b.observed), b.n.toLocaleString()])}
      />
    );
  }
  const g = Groups.safeParse(data);
  if (g.success) {
    return (
      <ChartFigure
        title={`Per-group rates by '${g.data.attribute}'`}
        summary={g.data.excluded ? `Excluded: ${g.data.excluded}` : "All declared groups measured."}
        chart={<GroupBars rows={g.data.groups} />}
        head={["group", "rows", "positives", "TPR", "selection rate"]}
        rows={g.data.groups.map((r) => [r.group, r.n.toLocaleString(), r.positives.toLocaleString(), n3(r.tpr), fmtValue(r.selection_rate)])}
      />
    );
  }
  const p = Psi.safeParse(data);
  if (p.success) {
    return <PsiFigure title="PSI per feature (eval vs reference)" rows={p.data.features} bands={p.data.bands} threshold={check.threshold?.max} />;
  }
  const s = PsiSlices.safeParse(data);
  if (s.success) {
    return (
      <div className="flex flex-col gap-4">
        {s.data.slices.map((sl) =>
          sl.n === 0 ? (
            <p key={sl.slice} className="text-sm text-muted-fg italic">Slice {sl.slice}: empty (no rows), not measured.</p>
          ) : (
            <PsiFigure key={sl.slice} title={`Slice ${sl.slice} (n=${sl.n.toLocaleString()})`} rows={sl.features} bands={s.data.bands} threshold={check.threshold?.max} />
          ),
        )}
      </div>
    );
  }
  return <DistributionEvidence check={check} />;
}

export const ml: PluginViews = { CheckEvidence: MlEvidence };
