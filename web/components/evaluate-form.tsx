"use client";

/**
 * Start an evaluation of your own target: pick the application type (plugin), a frozen
 * published test set, and the target's URL and version. The run is made by evalcore under the
 * signed-in user's token; the result links to the usual two-click report. Nothing is scored here.
 */
import { ArrowRight, Loader2, LogIn, Play } from "lucide-react";
import Link from "next/link";
import { useId, useMemo, useState } from "react";

import { CertifiedBanner } from "./honesty";
import { Button, Card, cx } from "./ui/primitives";

export type SetOption = { name: string; version: number; cases: number; plugin: string };

/** What each connector calls on the target, so people know which endpoint to give. */
const CONTRACT: Record<string, { label: string; expects: string; example: string }> = {
  rag: {
    label: "RAG / retrieval QA",
    expects: "A base URL serving POST /ask → {answer, retrieved: [{doc_id, chunk_id, text, score}]} and GET /corpus.",
    example: "https://rag.example.com?profile=baseline",
  },
  chat: {
    label: "Chatbot (OpenAI-compatible)",
    expects: "Any OpenAI-compatible base URL ending in /v1 (streaming /chat/completions). Pass the model as ?model=…",
    example: "https://chat.example.com/v1?model=my-model",
  },
  ml: {
    label: "Tabular classifier",
    expects: "A base URL serving POST /predict for a batch of rows → [{id, proba}]. Pick the model with ?model=…",
    example: "https://ml.example.com?model=gbm",
  },
  assistant: {
    label: "Assistant (traces)",
    expects: "An OpenAI-compatible /v1 endpoint that returns X-Trace-Id and serves GET /traces/{id}.",
    example: "https://assistant.example.com/v1?model=my-assistant",
  },
  echo: {
    label: "Echo (smoke test)",
    expects: "A base URL whose paths answer with status codes, as the echo target does.",
    example: "https://echo.example.com",
  },
};

const field = "min-w-0 rounded-lg border border-border bg-bg px-3 py-2 text-sm";

type Outcome =
  | { ok: true; run_id: string; certified: boolean; decision_reason: string }
  | { ok: false; error: string; status?: number };

export function EvaluateForm({ sets, signedIn, canRun }: { sets: SetOption[]; signedIn: boolean; canRun: boolean }) {
  const plugins = useMemo(() => {
    const order = Object.keys(CONTRACT); // the three applications first, then assistant and echo
    const rank = (p: string) => (order.includes(p) ? order.indexOf(p) : order.length);
    return [...new Set(sets.map((s) => s.plugin))].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  }, [sets]);
  const [plugin, setPlugin] = useState(plugins.includes("chat") ? "chat" : (plugins[0] ?? ""));
  const forPlugin = sets.filter((s) => s.plugin === plugin);
  const [setRef, setSetRef] = useState(forPlugin[0] ? `${forPlugin[0].name}@${forPlugin[0].version}` : "");
  const [target, setTarget] = useState("");
  const [version, setVersion] = useState("");
  const [seed, setSeed] = useState("42");
  const [pending, setPending] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const id = useId();
  const contract = CONTRACT[plugin];

  function choosePlugin(p: string) {
    setPlugin(p);
    const first = sets.find((s) => s.plugin === p);
    setSetRef(first ? `${first.name}@${first.version}` : "");
    setOutcome(null);
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setPending(true);
    setOutcome(null);
    const body = { plugin, set: setRef, target: target.trim(), target_version: version.trim(), ...(seed.trim() ? { seed: Number(seed) } : {}) };
    try {
      const res = await fetch("/api/runs", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
      const out = (await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }))) as Outcome;
      setOutcome(out.ok ? out : { ...out, status: res.status });
    } catch (err) {
      setOutcome({ ok: false, error: (err as Error).message });
    } finally {
      setPending(false);
    }
  }

  if (!signedIn) {
    return (
      <Card className="grid gap-3">
        <h2 className="text-base font-semibold">Sign in to start a run</h2>
        <p className="text-sm text-muted-fg">Runs are stored and audited under your name, so starting one needs a signed-in account with the runner role.</p>
        <Button variant="primary" asChild className="w-fit">
          <Link href="/signin?callbackUrl=%2Fevaluate" className="no-underline"><LogIn aria-hidden="true" className="size-4" /> Sign in</Link>
        </Button>
      </Card>
    );
  }

  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <Card>
        <form onSubmit={submit} className="grid gap-4" aria-describedby={`${id}-note`}>
          <fieldset className="grid gap-2">
            <legend className="mb-1 text-sm font-medium">Application type</legend>
            <div className="flex flex-wrap gap-2">
              {plugins.map((p) => (
                <label key={p} className={cx("cursor-pointer rounded-lg border px-3 py-1.5 text-sm has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-focus", p === plugin ? "border-accent-solid bg-accent-soft font-semibold" : "border-border bg-card hover:bg-muted")}>
                  <input type="radio" name="plugin" value={p} checked={p === plugin} onChange={() => choosePlugin(p)} className="sr-only" />
                  {CONTRACT[p]?.label ?? p}
                </label>
              ))}
            </div>
          </fieldset>

          <label htmlFor={`${id}-set`} className="grid gap-1.5 text-sm font-medium">
            Test set (frozen, reviewed)
            <select id={`${id}-set`} value={setRef} onChange={(e) => setSetRef(e.target.value)} className={field} required>
              {forPlugin.map((s) => (
                <option key={`${s.name}@${s.version}`} value={`${s.name}@${s.version}`}>
                  {s.name} v{s.version} · {s.cases} cases
                </option>
              ))}
            </select>
          </label>

          <label htmlFor={`${id}-target`} className="grid gap-1.5 text-sm font-medium">
            Target URL
            <input id={`${id}-target`} type="url" inputMode="url" required value={target} onChange={(e) => setTarget(e.target.value)} placeholder={contract?.example} className={cx(field, "font-mono")} />
            {contract ? <span className="text-xs font-normal text-muted-fg">{contract.expects}</span> : null}
          </label>

          <div className="grid gap-4 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <label htmlFor={`${id}-version`} className="grid gap-1.5 text-sm font-medium">
              Target version
              <input id={`${id}-version`} required maxLength={200} value={version} onChange={(e) => setVersion(e.target.value)} placeholder="my-model@2026-11-30" className={field} />
              <span className="text-xs font-normal text-muted-fg">Stored on the run so the result can be reproduced and reused.</span>
            </label>
            <label htmlFor={`${id}-seed`} className="grid gap-1.5 text-sm font-medium">
              Seed
              <input id={`${id}-seed`} type="number" min={0} step={1} value={seed} onChange={(e) => setSeed(e.target.value)} className={field} />
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" variant="primary" disabled={pending || !canRun || !setRef}>
              {pending ? <Loader2 aria-hidden="true" className="size-4 animate-spin" /> : <Play aria-hidden="true" className="size-4" />}
              {pending ? "Running…" : "Run evaluation"}
            </Button>
            {pending ? <span role="status" className="text-sm text-muted-fg">Every case is sent to your target; a chat set can take several minutes.</span> : null}
          </div>
          <p id={`${id}-note`} className="text-xs text-muted-fg">
            The target&apos;s host must be on the server&apos;s allow-list (EVAL_TARGET_ALLOWLIST), and the deployed service accepts
            only the paths and query options shown above. Never put a credential in the URL: it is stored with the run. An
            endpoint that needs a key is configured by the operator on the server.
          </p>
        </form>
      </Card>

      <div className="grid content-start gap-4" aria-live="polite">
        {!canRun ? (
          <Card className="text-sm">
            <h2 className="mb-1 text-base font-semibold">Runner role needed</h2>
            <p className="text-muted-fg">You are signed in, but your account cannot start runs. Ask an admin to add your login to EVAL_RUNNERS.</p>
          </Card>
        ) : null}
        {outcome?.ok ? (
          <>
            <CertifiedBanner certified={outcome.certified} reason={outcome.decision_reason} what={`Run ${outcome.run_id}`} />
            <Button variant="primary" asChild className="w-fit">
              <Link href={`/runs/${outcome.run_id}`} className="no-underline">Open the report <ArrowRight aria-hidden="true" className="size-4" /></Link>
            </Button>
          </>
        ) : null}
        {outcome && !outcome.ok ? (
          <p role="alert" className="rounded-lg bg-fail-bg p-4 text-sm text-fail-fg break-words">{outcome.error}</p>
        ) : null}
        {!outcome ? (
          <Card className="grid gap-2 text-sm">
            <h2 className="text-base font-semibold">What happens</h2>
            <ol className="ml-4 list-decimal space-y-1 text-muted-fg">
              <li>evalcore verifies the test set&apos;s checksum and calls your target once per case.</li>
              <li>Every check returns pass, fail, N/A or error with a reason and evidence.</li>
              <li>The thresholds in config decide certified or not; the report links each failing check to its cases.</li>
            </ol>
          </Card>
        ) : null}
      </div>
    </div>
  );
}
