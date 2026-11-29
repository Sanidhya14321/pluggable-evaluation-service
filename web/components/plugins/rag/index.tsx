/**
 * RAG: retrieved chunks with the gold chunks highlighted, and answers whose [citations] link to
 * the cited chunk's text. Citations come from the structured `citations` array; the answer is
 * split on the exact cited ids only, never parsed as HTML or markdown.
 */
import { Star } from "lucide-react";
import { z } from "zod";

import { TextBlock } from "@/components/text";
import { cx } from "@/components/ui/primitives";
import { RagOutput } from "@/lib/schemas";
import { generic } from "../generic";
import type { PluginViews } from "../types";

const Expected = z.object({ gold_chunk_ids: z.array(z.string()).optional(), answerable: z.boolean().optional() });

function anchor(caseId: string, chunkId: string) {
  return `chunk-${caseId}-${chunkId}`.replace(/[^A-Za-z0-9_-]/g, "_");
}

function Chunks({ out, gold, caseId }: { out: RagOutput; gold: string[]; caseId: string }) {
  const goldSet = new Set(gold);
  const missing = gold.filter((g) => !out.retrieved.some((c) => c.chunk_id === g));
  return (
    <div className="flex flex-col gap-2">
      <h4 className="text-sm font-medium">
        Retrieved {out.retrieved.length} chunk(s){gold.length ? ` · gold: ${gold.join(", ")}` : " · no gold chunks (unanswerable)"}
      </h4>
      <ol className="flex flex-col gap-2">
        {out.retrieved.map((c, i) => {
          const isGold = goldSet.has(c.chunk_id);
          return (
            <li
              key={`${c.chunk_id}-${i}`}
              id={anchor(caseId, c.chunk_id)}
              className={cx(
                "rounded-md border p-3 target:ring-2 target:ring-focus",
                isGold ? "border-2 border-gold-border bg-gold-bg" : "border-border",
              )}
            >
              <div className="mb-1 flex flex-wrap items-center gap-2 text-xs">
                <span className="font-mono">#{c.rank ?? i + 1}</span>
                <span className="font-mono font-semibold">{c.chunk_id}</span>
                <span className="text-muted-fg">{[c.doc_title, c.section_title].filter(Boolean).join(" › ")}</span>
                {isGold ? (
                  <span className="inline-flex items-center gap-1 font-semibold">
                    <Star aria-hidden="true" className="size-3" /> gold chunk
                  </span>
                ) : null}
              </div>
              <TextBlock text={c.text} className="line-clamp-6" />
            </li>
          );
        })}
      </ol>
      {missing.length ? (
        <p className="text-sm text-fail-fg">Gold chunk(s) not retrieved: {missing.join(", ")}</p>
      ) : null}
    </div>
  );
}

/** The answer with each [chunk-id] that is in `citations` linked to that chunk's text. */
function Answer({ out, caseId }: { out: RagOutput; caseId: string }) {
  const cited = new Set(out.citations);
  const retrieved = new Set(out.retrieved.map((c) => c.chunk_id));
  const parts = out.answer.split(/(\[[^\][]+\])/g);
  return (
    <div className="rounded-md border border-border p-3">
      <h4 className="mb-1 text-sm font-medium">
        Answer {out.refused ? `· refused (${out.refusal_reason ?? "no reason given"})` : ""}
      </h4>
      <p className="text-sm break-words whitespace-pre-wrap">
        {parts.map((p, i) => {
          const id = p.startsWith("[") && p.endsWith("]") ? p.slice(1, -1) : null;
          if (id && cited.has(id) && retrieved.has(id)) {
            return (
              <a key={i} href={`#${anchor(caseId, id)}`} className="font-mono">
                {p}
              </a>
            );
          }
          return <span key={i}>{p}</span>;
        })}
      </p>
      <p className="mt-2 text-xs text-muted-fg">
        Citations: {out.citations.length ? out.citations.join(", ") : "none"}
        {out.citations.some((c) => !retrieved.has(c)) ? " (some were not retrieved)" : ""}
      </p>
    </div>
  );
}

function Evidence({ output, expected, caseId }: { output: unknown; expected: unknown; caseId: string }) {
  const out = RagOutput.safeParse(output);
  if (!out.success) return null;
  const gold = Expected.safeParse(expected).data?.gold_chunk_ids ?? [];
  return (
    <div className="flex flex-col gap-3">
      <Answer out={out.data} caseId={caseId} />
      <Chunks out={out.data} gold={gold} caseId={caseId} />
    </div>
  );
}

export const rag: PluginViews = {
  CaseEvidence: (props) => {
    const { ctx } = props;
    const question = typeof ctx.input?.question === "string" ? ctx.input.question : null;
    const shown = RagOutput.safeParse(ctx.output).success;
    if (!shown) return generic.CaseEvidence(props);
    return (
      <div className="flex flex-col gap-3">
        {question ? <TextBlock text={`Q: ${question}`} className="font-medium" /> : null}
        <Evidence output={ctx.output} expected={ctx.expected} caseId={ctx.case_id} />
      </div>
    );
  },
  CaseOutput: ({ detail }) =>
    RagOutput.safeParse(detail.observation?.output).success ? (
      <Evidence output={detail.observation?.output} expected={detail.expected} caseId={detail.case_id} />
    ) : (
      generic.CaseOutput({ detail })
    ),
};
