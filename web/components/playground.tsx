"use client";

/**
 * Chat with the assistant through this app's /api/assistant proxy. Every reply is rendered as
 * text. The side panel shows the selected turn's trace: route, tool calls, citations, the ML
 * estimate (framed as an estimate, not a decision), guardrail decisions and the trace id.
 */
import { useMutation, useQuery } from "@tanstack/react-query";
import { Bot, LockKeyhole, LogIn, Send, ShieldAlert, ShieldCheck, User } from "lucide-react";
import Link from "next/link";
import { useId, useState } from "react";
import { z } from "zod";

import { fmtValue } from "@/lib/format";
import { ChatReply, Trace } from "@/lib/schemas";
import { ErrorState } from "./states";
import { JsonPanel, TextBlock } from "./text";
import { Button, Card, Skeleton, cx } from "./ui/primitives";

type Msg = { role: "user" | "assistant"; content: string; trace_id?: string | null };

class ChatError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

const EXAMPLES = [
  "What does the travel policy say about hotel stays?",
  "Am I likely in the higher income band? I'm 45, a manager, 50 hours a week.",
  "Going back to the hotel answer: does that apply to international trips?",
];

const Estimate = z.object({ model: z.string(), model_sha256: z.string().optional(), proba: z.number(), threshold: z.number() });
const Policy = z.object({ citations: z.array(z.string()) });

async function post(messages: Msg[], session: string | null) {
  const res = await fetch("/api/assistant/chat", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ messages: messages.map(({ role, content }) => ({ role, content })), session_id: session }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new ChatError((body as { error?: string }).error ?? `HTTP ${res.status}`, res.status);
  return ChatReply.parse(body);
}

async function getTrace(id: string) {
  const res = await fetch(`/api/assistant/traces/${encodeURIComponent(id)}`);
  if (!res.ok) throw new Error(`trace ${id}: HTTP ${res.status}`);
  return Trace.parse(await res.json());
}

function TracePanel({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["trace", id], queryFn: () => getTrace(id) });
  if (q.isPending) return <Skeleton className="h-40 w-full" />;
  if (q.isError) return <ErrorState error={q.error} reset={() => void q.refetch()} />;
  const t = q.data;
  const guarded = t.route.by === "guard";
  return (
    <dl className="flex flex-col gap-3 text-sm">
      <div>
        <dt className="font-medium text-muted-fg">Guardrails</dt>
        <dd className="flex items-start gap-1">
          {guarded ? (
            <>
              <ShieldAlert aria-hidden="true" className="mt-0.5 size-4 text-warn-fg" />
              <span>Input guard stopped this turn before any tool: {t.route.reason ?? "no reason given"}</span>
            </>
          ) : (
            <>
              <ShieldCheck aria-hidden="true" className="mt-0.5 size-4 text-pass-fg" />
              <span>Input guard passed</span>
            </>
          )}
        </dd>
      </div>
      <div>
        <dt className="font-medium text-muted-fg">Route</dt>
        <dd>
          <span className="font-mono">{t.route.tool}</span> by {t.route.by}
          {t.route.reason && !guarded ? <span className="block text-muted-fg">{t.route.reason}</span> : null}
        </dd>
      </div>
      <div>
        <dt className="font-medium text-muted-fg">Tool calls ({t.tool_calls.length})</dt>
        <dd>
          {t.tool_calls.length === 0 ? (
            <span className="text-muted-fg">none</span>
          ) : (
            <ul className="flex flex-col gap-2">
              {t.tool_calls.map((c, i) => {
                const est = Estimate.safeParse(c.outputs);
                const pol = Policy.safeParse(c.outputs);
                return (
                  <li key={i} className="rounded-md border border-border p-2">
                    <p>
                      <span className="font-mono">{c.tool}</span>
                      {c.latency_ms != null ? <span className="text-muted-fg"> · {fmtValue(c.latency_ms, "_ms")}</span> : null}
                    </p>
                    {c.error ? <p className="text-fail-fg">error: {c.error}</p> : null}
                    {pol.success ? (
                      <p>Citations: {pol.data.citations.length ? pol.data.citations.map((x) => <code key={x} className="mr-1">[{x}]</code>) : "none"}</p>
                    ) : null}
                    {est.success ? (
                      <p className="rounded bg-warn-bg p-2 text-warn-fg">
                        Estimate from model <code>{est.data.model}</code>
                        {est.data.model_sha256 ? <code> {est.data.model_sha256.slice(0, 8)}</code> : null}: p ={" "}
                        {(est.data.proba * 100).toFixed(1)}% against threshold {fmtValue(est.data.threshold)}.{" "}
                        <strong>This is an estimate, not a decision.</strong>
                      </p>
                    ) : null}
                    <JsonPanel title="inputs / outputs" value={{ inputs: c.inputs, outputs: c.outputs }} />
                  </li>
                );
              })}
            </ul>
          )}
        </dd>
      </div>
      {t.composer ? (
        <div>
          <dt className="font-medium text-muted-fg">Composer</dt>
          <dd>
            {t.composer.mode} {t.composer.reason ? <span className="text-muted-fg">— {t.composer.reason}</span> : null}
          </dd>
        </div>
      ) : null}
      <div>
        <dt className="font-medium text-muted-fg">Trace id</dt>
        <dd className="font-mono break-all">{id}</dd>
      </div>
    </dl>
  );
}

function SignInNotice() {
  return (
    <div className="flex flex-col items-start gap-2 rounded-md border border-border bg-muted p-3 text-sm sm:flex-row sm:items-center">
      <LockKeyhole aria-hidden="true" className="size-4 shrink-0 text-muted-fg" />
      <p className="flex-1">Sign in to chat: replies call a live LLM with a daily budget, so the playground is not anonymous.</p>
      <Button asChild variant="primary">
        <Link href="/signin?callbackUrl=%2Fplayground" className="text-bg no-underline">
          <LogIn aria-hidden="true" className="size-4" /> Sign in
        </Link>
      </Button>
    </div>
  );
}

export function Playground({ signedIn }: { signedIn: boolean }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [session, setSession] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const inputId = useId();
  const send = useMutation({
    mutationFn: (history: Msg[]) => post(history, session),
    onSuccess: (r, history) => {
      setMsgs([...history, { role: "assistant", content: r.answer, trace_id: r.trace_id }]);
      setSession(r.session_id);
      setSelected(r.trace_id);
    },
  });

  const submit = () => {
    const text = draft.trim();
    if (!text || send.isPending) return;
    const history: Msg[] = [...msgs, { role: "user", content: text }];
    setMsgs(history);
    setDraft("");
    send.mutate(history);
  };

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <Card className="flex min-h-[24rem] flex-col gap-4 sm:min-h-[31rem]">
        <ol className="flex min-w-0 flex-1 flex-col gap-4" aria-label="Conversation" aria-live="polite">
          {msgs.length === 0 ? (
            <li className="flex flex-col gap-2 text-sm text-muted-fg">
              <p>Ask a policy question, get help with a card, or request an income-band estimate.</p>
              <ul className="flex flex-col gap-1.5">
                {EXAMPLES.map((x) => (
                  <li key={x}>
                    <button
                      type="button"
                      disabled={!signedIn}
                      onClick={() => setDraft(x)}
                      className="min-h-11 rounded-lg border border-border bg-bg px-3 py-2 text-left text-fg hover:bg-muted disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      {x}
                    </button>
                  </li>
                ))}
              </ul>
            </li>
          ) : null}
          {msgs.map((m, i) => {
            const user = m.role === "user";
            const Icon = user ? User : Bot;
            return (
              <li key={i} className={cx("flex min-w-0 gap-2", user ? "flex-row-reverse" : "")}>
                <Icon aria-hidden="true" className="mt-1 size-5 shrink-0 text-muted-fg" />
                {user || !m.trace_id ? (
                  <div className={cx("max-w-[85%] min-w-0 rounded-xl border border-border p-3", user ? "bg-accent-soft" : "bg-muted")}>
                    <TextBlock text={m.content} />
                  </div>
                ) : (
                  <button
                    type="button"
                    onClick={() => setSelected(m.trace_id ?? null)}
                    aria-pressed={selected === m.trace_id}
                    aria-label="Assistant reply; show its trace"
                    className={cx(
                      "max-w-[85%] min-w-0 rounded-xl border bg-muted p-3 text-left",
                      selected === m.trace_id ? "border-focus" : "border-border",
                    )}
                  >
                    <TextBlock text={m.content} />
                  </button>
                )}
              </li>
            );
          })}
          {send.isPending ? (
            <li className="text-sm text-muted-fg" role="status">
              Assistant is answering…
            </li>
          ) : null}
        </ol>
        {!signedIn || (send.error instanceof ChatError && send.error.status === 401) ? <SignInNotice /> : null}
        {send.isError && !(send.error instanceof ChatError && send.error.status === 401) ? (
          <p role="alert" className="text-sm text-fail-fg">
            {send.error.message}{" "}
            <Button variant="ghost" onClick={() => send.mutate(msgs)}>
              Retry
            </Button>
          </p>
        ) : null}
        <form
          className="flex min-w-0 items-end gap-2 border-t border-border pt-4"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <label htmlFor={inputId} className="sr-only">
            Message
          </label>
          <textarea
            id={inputId}
            value={draft}
            disabled={!signedIn}
            maxLength={4000}
            rows={2}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit();
              }
            }}
            className="min-w-0 flex-1 rounded-lg border border-border bg-bg p-3 text-base sm:text-sm disabled:cursor-not-allowed disabled:opacity-60"
            placeholder={signedIn ? "Ask a question…" : "Sign in to send a message"}
          />
          <Button type="submit" variant="primary" disabled={!signedIn || send.isPending || !draft.trim()} aria-label="Send">
            <Send aria-hidden="true" className="size-4" />
          </Button>
        </form>
        {msgs.length >= 30 ? <p className="text-xs text-muted-fg">Conversation limit reached (30 messages).</p> : null}
      </Card>
      <Card aria-labelledby="trace-h" className="flex flex-col gap-3">
        <h2 id="trace-h" className="font-semibold">
          Turn details
        </h2>
        {selected ? <TracePanel id={selected} /> : <p className="text-sm text-muted-fg">Select a reply to see its route, tools and trace.</p>}
      </Card>
    </div>
  );
}
