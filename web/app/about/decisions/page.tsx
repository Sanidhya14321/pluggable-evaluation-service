import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/primitives";

export const metadata: Metadata = {
  title: "Decisions",
  description: "The key trade-offs, and what was cut, with links to docs/TECHNICAL.md.",
};

const DOC = "https://github.com/Sanidhya14321/pluggable-evaluation-service/blob/main/docs/TECHNICAL.md";

const DECISIONS: [string, string][] = [
  ["The runner is the only catch-all.", "A connector or check exception becomes error for that case or check, so a crash can never look like a pass, and error counts as fail."],
  ["Two witnesses for test-set integrity.", "The published file is read-only and checksum-verified, and the database keeps a copy; a run is refused when they disagree, which catches a file rewritten with a fresh checksum."],
  ["Review is pinned to content.", "A review records the case's content hash. Editing a reviewed case, in a draft or a fork, makes it unreviewed again."],
  ["The decision is stored on the run.", "The report shows the decision as it was made, even if thresholds change later."],
  ["N/A is excluded from aggregates, and an all-N/A run is not certified.", "Absence of evidence is not a pass."],
  ["Scores in code; an LLM judge only where code cannot decide.", "Only hedged chat turns go to the judge, whose pinned model is named in the report."],
  ["Release certification is the one deliberate core addition in Part 5.", "It is still app-agnostic: the manifest names plugins and the core resolves them through the registry."],
  ["The assistant's playground lives in the assistant, not in evalcore.", "Putting tools and routes in the core would break the app-agnostic rule."],
  ["Extensions, not core features, for conformance and history.", "Read-only routers discovered by entry point, like plugins, so the core imports none of them."],
];

const CUTS: [string, string][] = [
  ["An async job queue.", "Runs are synchronous; a queue adds infrastructure without changing a verdict."],
  ["A UI test-set editor.", "Drafts are JSON with a review queue in the UI; the review gate and checksum matter more."],
  ["An LLM faithfulness judge as a required gate.", "Code-computed checks gate instead."],
  ["Alerting.", "History and drift are shown in the app; no pager."],
  ["Database migrations framework.", "The schema only grows; additive columns are added at start-up."],
  ["Multi-tenancy.", "One organisation. (Authentication was cut from the first 72 hours and added in Part 6: GitHub sign-in, roles and API keys.)"],
];

export default function Decisions() {
  return (
    <>
      <PageHeader title="Decisions and cuts" kicker="The trade-offs that shaped the system" />
      <section className="flex flex-col gap-3">
        <h2>Key decisions</h2>
        <ul>
          {DECISIONS.map(([d, why]) => (
            <li key={d}><strong>{d}</strong> {why}</li>
          ))}
        </ul>
      </section>
      <section className="flex flex-col gap-3">
        <h2>What we cut, and why</h2>
        <ul>
          {CUTS.map(([d, why]) => (
            <li key={d}><strong>{d}</strong> {why}</li>
          ))}
        </ul>
        <p>
          The full list, with every assumption, is in <a href={`${DOC}#decisions`}>docs/TECHNICAL.md › Decisions</a> and{" "}
          <a href={`${DOC}#trade-offs--cuts`}>› Trade-offs / cuts</a>.
        </p>
      </section>
    </>
  );
}
