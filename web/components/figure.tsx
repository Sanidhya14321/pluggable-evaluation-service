import type { ReactNode } from "react";

/**
 * A chart with its accessible alternative: the chart is decorative for assistive tech
 * (aria-hidden), and the same numbers are always available as a real <table>.
 */
export function ChartFigure({
  title,
  summary,
  chart,
  head,
  rows,
}: {
  title: string;
  summary: string;
  chart: ReactNode;
  head: string[];
  rows: ReactNode[][];
}) {
  return (
    <figure className="flex flex-col gap-2 rounded-lg border border-border p-4">
      <figcaption>
        <span className="font-semibold">{title}</span>
        <span className="block text-sm text-muted-fg">{summary}</span>
      </figcaption>
      {/* inert: visual only (no focus, no AT); the same numbers are in the table below */}
      <div aria-hidden="true" inert>
        {chart}
      </div>
      <details>
        <summary className="cursor-pointer text-sm">Data table</summary>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">{title}</caption>
            <thead className="text-xs text-muted-fg uppercase">
              <tr>
                {head.map((h) => (
                  <th key={h} scope="col" className="px-2 py-1">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border font-mono tabular-nums">
              {rows.map((r, i) => (
                <tr key={i}>
                  {r.map((cell, j) => (
                    <td key={j} className="px-2 py-1">
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
