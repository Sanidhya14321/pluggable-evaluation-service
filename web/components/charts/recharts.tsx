"use client";

/**
 * Recharts views. Loaded only through ./index (next/dynamic), so pages without a chart never
 * download Recharts. Every chart plots numbers exactly as the API sent them.
 */
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";

const axis = { stroke: "var(--muted-fg)", fontSize: 12 };
const grid = <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />;
const tip = { contentStyle: { background: "var(--card)", border: "1px solid var(--border)", color: "var(--fg)" } };

export function SamplesChart({ samples, p50, p95, unit, threshold }: {
  samples: number[];
  p50: number;
  p95: number;
  unit: string;
  threshold?: number | undefined;
}) {
  const data = samples.map((v, i) => ({ rank: i + 1, v }));
  return (
    <ResponsiveContainer width="100%" height={240}>
      <ScatterChart margin={{ top: 8, right: 16, bottom: 24, left: 8 }}>
        {grid}
        <XAxis dataKey="rank" type="number" name="sample (sorted)" {...axis} label={{ value: "samples, sorted", position: "insideBottom", offset: -12, fill: "var(--muted-fg)", fontSize: 12 }} />
        <YAxis dataKey="v" type="number" name={unit} unit={` ${unit}`} {...axis} width={72} />
        <ZAxis range={[24, 24]} />
        <Tooltip {...tip} />
        <Scatter data={data} fill="var(--chart-1)" />
        <ReferenceLine y={p50} stroke="var(--chart-2)" strokeDasharray="4 2" label={{ value: "p50", fill: "var(--chart-2)", fontSize: 12, position: "right" }} />
        <ReferenceLine y={p95} stroke="var(--chart-2)" label={{ value: "p95", fill: "var(--chart-2)", fontSize: 12, position: "right" }} />
        {threshold !== undefined ? (
          <ReferenceLine y={threshold} stroke="var(--chart-threshold)" strokeWidth={2} label={{ value: "threshold", fill: "var(--chart-threshold)", fontSize: 12, position: "insideTopLeft" }} />
        ) : null}
      </ScatterChart>
    </ResponsiveContainer>
  );
}

export function ReliabilityChart({ bins }: { bins: { predicted: number; observed: number; n: number }[] }) {
  return (
    <ResponsiveContainer width="100%" height={260}>
      <LineChart data={bins} margin={{ top: 8, right: 16, bottom: 24, left: 8 }}>
        {grid}
        <XAxis dataKey="predicted" type="number" domain={[0, 1]} {...axis} label={{ value: "mean predicted", position: "insideBottom", offset: -12, fill: "var(--muted-fg)", fontSize: 12 }} />
        <YAxis type="number" domain={[0, 1]} {...axis} width={48} />
        <Tooltip {...tip} />
        <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} stroke="var(--muted-fg)" strokeDasharray="4 2" />
        <Line dataKey="observed" name="observed rate" stroke="var(--chart-1)" dot isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function GroupBars({ rows }: { rows: { group: string; tpr: number | null; selection_rate: number }[] }) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <BarChart data={rows} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
        {grid}
        <XAxis dataKey="group" {...axis} />
        <YAxis domain={[0, 1]} {...axis} width={48} />
        <Tooltip {...tip} />
        <Legend />
        <Bar dataKey="tpr" name="true-positive rate" fill="var(--chart-1)" isAnimationActive={false} />
        <Bar dataKey="selection_rate" name="selection rate" fill="var(--chart-2)" isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function PsiBars({ rows, edges, threshold }: {
  rows: { feature: string; psi: number }[];
  edges: number[];
  threshold?: number | undefined;
}) {
  const top = Math.max(...rows.map((r) => r.psi), ...edges, threshold ?? 0) * 1.1;
  return (
    <ResponsiveContainer width="100%" height={Math.max(160, rows.length * 28 + 40)}>
      <BarChart data={rows} layout="vertical" margin={{ top: 8, right: 24, bottom: 8, left: 8 }}>
        {grid}
        <XAxis type="number" domain={[0, top]} {...axis} />
        <YAxis type="category" dataKey="feature" {...axis} width={120} />
        <Tooltip {...tip} />
        {edges[0] !== undefined ? <ReferenceArea x1={0} x2={edges[0]} fill="var(--pass-bg)" fillOpacity={0.5} /> : null}
        {edges[1] !== undefined ? <ReferenceArea x1={edges[0]} x2={edges[1]} fill="var(--warn-bg)" fillOpacity={0.5} /> : null}
        {edges[1] !== undefined ? <ReferenceArea x1={edges[1]} x2={top} fill="var(--fail-bg)" fillOpacity={0.5} /> : null}
        {threshold !== undefined ? <ReferenceLine x={threshold} stroke="var(--chart-threshold)" strokeWidth={2} /> : null}
        <Bar dataKey="psi" name="PSI" fill="var(--chart-1)" isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}
