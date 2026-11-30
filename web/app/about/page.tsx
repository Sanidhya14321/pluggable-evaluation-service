import type { Metadata } from "next";
import Link from "next/link";

import { PageHeader } from "@/components/ui/primitives";

export const metadata: Metadata = {
  title: "About",
  description: "What evalcore is, who it is for, and how to get access to the demo.",
};

const REPO = "https://github.com/Sanidhya14321/pluggable-evaluation-service";

export default function About() {
  return (
    <>
      <PageHeader title="About evalcore" kicker="A pluggable evaluation service, built for the StatusNeo FDE brief" />
      <section className="flex flex-col gap-3">
        <h2>The problem</h2>
        <p>
          Teams ship AI features (a policy RAG bot, a scoped chatbot, tabular classifiers) and need a trustworthy answer to
          &ldquo;is this release good enough?&rdquo;. A demo, a vibe check or one average score doesn&apos;t give that answer.
        </p>
        <h2>What it does</h2>
        <ul>
          <li><strong>Frozen, reviewed test sets:</strong> a sha256 checksum, and a new version for any edit. LLM-drafted cases can&apos;t be published until each one is reviewed. Where a review was delegated to a script rather than a person (the ML sets, 4 RAG cases), conformance rule R03 reports it as a failure.</li>
          <li><strong>Four honest verdict states:</strong> pass, fail, N/A and error, each with a reason and an evidence pointer. N/A is never 0, and a crash is an error that counts as a fail.</li>
          <li><strong>Uncertainty stated:</strong> 95% bootstrap intervals, and a low-confidence flag when n &lt; 30 or the interval straddles the threshold. Latency is p50/p95, never a mean.</li>
          <li><strong>Reproducible runs:</strong> seeds, a pinned LLM at temperature 0, response caches, and the dataset hash, target version and config hash stored on every run. The evaluator&apos;s own LLM (judge, simulated user) is recorded on its runs; RAG runs record the bot&apos;s model in each raw response.</li>
          <li><strong>A decision:</strong> certified or not, from thresholds in config, also given as the CLI exit code (0 / 1).</li>
          <li><strong>Pluggable:</strong> a new application type is a plugin (connector + checks) with no change to the core.</li>
        </ul>
        <h2 id="access">Demo access</h2>
        <ul>
          <li><strong>Reading:</strong> sign in with GitHub (top right). Any signed-in GitHub account is a viewer and can read reports, releases, runs, history and conformance; the production API does not serve them anonymously. Then start at the <Link href="/dashboard">dashboard</Link>.</li>
          <li><strong>Reviewing and publishing test sets:</strong> evalcore grants the reviewer, runner or admin role only to GitHub logins in its configuration. Ask the maintainer to add yours.</li>
          <li><strong>The assistant:</strong> the <Link href="/playground">playground</Link> works for any signed-in GitHub account. It is rate limited per user and per IP, and has a daily LLM token budget.</li>
          <li><strong>Code and docs:</strong> <a href={REPO}>{REPO.replace("https://", "")}</a>: README, docs/TECHNICAL.md, docs/ARCHITECTURE.md, AI_LOG.md.</li>
        </ul>
      </section>
    </>
  );
}
