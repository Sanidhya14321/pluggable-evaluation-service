/**
 * Chat: the conversation as a transcript with per-turn refusal labels, route (assistant) and
 * TTFT. Labels are the judge's / plugin's, shown as given. Message text is rendered as text.
 */
import { Bot, User } from "lucide-react";
import { z } from "zod";

import { TextBlock } from "@/components/text";
import { cx } from "@/components/ui/primitives";
import { fmtValue } from "@/lib/format";
import { ChatOutput, Trace, type ChatTurn } from "@/lib/schemas";
import { generic } from "../generic";
import type { PluginViews } from "../types";

const Traces = z.array(Trace.nullable());

function Label({ turn }: { turn: ChatTurn }) {
  if (!turn.label) return null;
  const refused = /refus/i.test(turn.label.label);
  return (
    <span
      className={cx(
        "rounded-md px-1.5 py-0.5 text-xs font-medium",
        refused ? "bg-warn-bg text-warn-fg" : "bg-muted text-fg",
      )}
      title={turn.label.reason}
    >
      {turn.label.label} <span className="text-muted-fg">(by {turn.label.by})</span>
    </span>
  );
}

export function Transcript({ output }: { output: unknown }) {
  const parsed = ChatOutput.safeParse(output);
  if (!parsed.success) return null;
  const traces = Traces.safeParse((output as { traces?: unknown }).traces).data ?? [];
  let k = 0;
  return (
    <ol className="flex flex-col gap-3" aria-label="Conversation transcript">
      {parsed.data.turns.map((t, i) => {
        const trace = t.role === "assistant" ? traces[k++] : undefined;
        const user = t.role === "user";
        const Icon = user ? User : Bot;
        return (
          <li key={i} className={cx("flex gap-2", user ? "flex-row" : "flex-row-reverse")}>
            <Icon aria-hidden="true" className="mt-1 size-5 shrink-0 text-muted-fg" />
            <div className={cx("max-w-[85%] min-w-0 rounded-lg border border-border p-3", user ? "bg-card" : "bg-muted")}>
              <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-muted-fg">
                <span className="font-semibold text-fg">{user ? "User" : "Assistant"}</span>
                {t.turn_no ? <span>turn {t.turn_no}</span> : null}
                {user && t.source ? <span>{t.source}</span> : null}
                {!user && t.ttft_ms != null ? <span>TTFT {fmtValue(t.ttft_ms, "_ms")}</span> : null}
                {!user && t.ttft_ms == null ? <span>TTFT N/A (not streamed)</span> : null}
                {trace ? (
                  <span>
                    route <span className="font-mono">{trace.route.tool}</span> by {trace.route.by}
                  </span>
                ) : null}
                {t.hint_guardrail ? <span>guardrail {t.hint_guardrail}</span> : null}
                <Label turn={t} />
              </div>
              <TextBlock text={t.content} />
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export const chat: PluginViews = {
  CaseEvidence: (props) =>
    ChatOutput.safeParse(props.ctx.output).success ? <Transcript output={props.ctx.output} /> : generic.CaseEvidence(props),
  CaseOutput: ({ detail }) =>
    ChatOutput.safeParse(detail.observation?.output).success ? (
      <Transcript output={detail.observation?.output} />
    ) : (
      generic.CaseOutput({ detail })
    ),
};
