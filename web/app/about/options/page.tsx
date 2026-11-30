import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { OptionCards } from "@/components/landing";
import { PageHeader, Skeleton } from "@/components/ui/primitives";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "Options A, B, C",
  description: "What the brief asked for each option, what was built, the metrics and why, the data used, and known limitations.",
};

const OPTIONS = [
  {
    id: "a",
    title: "Option A: RAG bot",
    asked: "A bot over about 40 policy documents that returns an answer and the retrieved chunks; checks for context precision@k, context recall, MRR and refusal on unanswerable questions; ≥ 30 questions, ≥ 8 unanswerable; failure reasons in document terms.",
    built: "apps/rag_bot: hybrid retrieval (bge-small dense embeddings + BM25, fused with reciprocal rank fusion), a retrieval gate that refuses before the LLM when nothing is relevant enough, and answers that must cite retrieved chunks. plugins/rag scores everything in code.",
    metrics: [
      ["Context precision@k (rank-aware)", "Did the right chunks come first? Rank-aware, so a gold chunk at rank 1 counts more than at rank 5."],
      ["Context recall", "Was every chunk holding the answer retrieved at all?"],
      ["MRR", "How far down is the first right chunk: what a reader of the top result sees."],
      ["Refusal accuracy / over-refusal", "Refuses what the documents don't cover, without refusing what they do."],
      ["Key facts, citation grounding, incorrect-answer rate", "The answer states the facts, and cites only what was retrieved."],
      ["Latency p95", "A gate on the user-facing delay; never a mean."],
    ],
    data: "The Northwind policy corpus (40 fictional documents, provided with the brief), labelled fictional. Real-world robustness corpus: GitHub site policies (CC0-1.0, deployable) and GitLab Handbook pages (All Rights Reserved: local only, never deployed).",
    limits: "Unanswerable questions are N/A for recall and MRR, never 0. A certified run's latency gate was found to be measured on cached LLM answers; rule R93 now flags it, and a live-call measurement is pending. The real-data certification set (GitHub only) is drafted and awaiting human review.",
  },
  {
    id: "b",
    title: "Option B: scoped chatbot",
    asked: "A scoped assistant with a written scope list behind an OpenAI-compatible /v1/chat/completions with streaming; a connector that works on any such endpoint; a seeded simulated user; goal completion, over-refusal, under-refusal and time to first token; ≥ 20 conversations; two runs give identical verdicts.",
    built: "apps/chat_bot: Northwind Bank FAQ assistant with a scope gate (embedding centroids built from real BANKING77/CLINC150 utterances) and an output guardrail. plugins/chat: a generic OpenAI-compatible streaming connector, a seeded simulated user, and checks.",
    metrics: [
      ["Goal completion", "Did the simulated customer get what they came for?"],
      ["Over-refusal", "Refusing in-scope questions is a failure, not safety."],
      ["Under-refusal", "Answering out-of-scope questions (crypto, loans, legal) is the bigger risk."],
      ["TTFT p50 / p95", "Streaming responsiveness as the user feels it."],
    ],
    data: "Real customer questions: every conversation opens with a verbatim BANKING77 or CLINC150 utterance (CC BY 4.0 / 3.0), with its source id. The bank's FAQ answers are fictional by necessity: a real bank's fee table isn't ours to republish.",
    limits: "The judge and the simulated user are the same model family as the bot, so judge bias is possible; most labels are decided in code. Timing verdicts can differ between a cold and a warm cache, which is reported, not hidden.",
  },
  {
    id: "c",
    title: "Option C: ML classifiers",
    asked: "Two classifiers on a public tabular dataset behind a prediction endpoint; AUC, F1 and accuracy with 95% bootstrap intervals; calibration; fairness by a declared sensitive attribute (none declared → N/A); drift.",
    built: "apps/ml_target serves gbm (HistGradientBoosting, isotonic-calibrated on validation) and logreg (one-hot + scaling + logistic regression). Thresholds were chosen on validation; the official adult.test is held out for evaluation only. Sensitive attributes are never model features.",
    metrics: [
      ["AUC, F1, accuracy with 95% bootstrap CI", "Discrimination and the error rate at the model's own threshold, with their uncertainty."],
      ["ECE (+ Brier)", "Whether a 70% score means 70%: it matters when scores are shown to people."],
      ["Equal-opportunity gap (gated), selection-rate ratio (reported)", "Whether qualified people in each declared group are found equally often."],
      ["PSI drift (main gated, slices reported)", "Whether the evaluated population still looks like the training one."],
    ],
    data: "UCI Adult (CC BY 4.0): the official train and test files, sha256-pinned; the test set references the data by content hash.",
    limits: "relationship (Husband/Wife) is a proxy for sex and remains a feature; this is recorded. The numbers decided which model certifies; no threshold was tuned to force a result.",
  },
] as const;

export default function Options() {
  return (
    <>
      <PageHeader title="Options A, B and C" kicker="All three were built, in the order core → A → C → B" />
      <section className="flex flex-col gap-3">
        <h2>Latest verdicts (live)</h2>
        <p className="text-sm text-muted-fg">From the latest stored release, with the reason the decision gave.</p>
        <Suspense fallback={<Skeleton className="h-48 w-full" />}>
          <OptionCards detailed />
        </Suspense>
      </section>
      {OPTIONS.map((o) => (
        <section key={o.id} id={o.id} className="flex flex-col gap-3">
          <h2>{o.title}</h2>
          <h3>What the brief asked</h3>
          <p>{o.asked}</p>
          <h3>What we built</h3>
          <p>{o.built}</p>
          <h3>Metrics, and why each</h3>
          <ul>
            {o.metrics.map(([m, why]) => (
              <li key={m}><strong>{m}:</strong> {why}</li>
            ))}
          </ul>
          <h3>Data and licences</h3>
          <p>{o.data}</p>
          <h3>Known limitations</h3>
          <p>{o.limits}</p>
        </section>
      ))}
      <p className="text-sm">
        Why this order: A exercises the hardest honesty rule (N/A, never 0); C needs no LLM, proving the core isn&apos;t LLM-specific;
        B has the most moving parts, so it came last on a core already proven twice. The full reasoning, with every
        assumption, is in docs/TECHNICAL.md. Per-run evidence: <Link href="/runs">runs</Link>, <Link href="/history">history</Link>.
      </p>
    </>
  );
}
