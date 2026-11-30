import type { Metadata } from "next";

import { RunFlow } from "@/components/landing";
import { PageHeader } from "@/components/ui/primitives";

export const metadata: Metadata = {
  title: "Architecture",
  description: "Deployment topology, where the core ends and plugins begin, and the flow of one evaluation run.",
};

type Box = { id: string; x: number; y: number; w: number; label: string; sub: string };
const BOXES: Box[] = [
  { id: "web", x: 10, y: 20, w: 180, label: "Vercel", sub: "Next.js frontend, GitHub sign-in" },
  { id: "api", x: 260, y: 20, w: 190, label: "Render", sub: "evalcore API + plugins" },
  { id: "ec2", x: 520, y: 20, w: 200, label: "AWS EC2 (Caddy)", sub: "RAG · chat · ML · assistant · echo" },
  { id: "neon", x: 260, y: 150, w: 190, label: "Neon Postgres", sub: "evalcore + assistant schemas" },
  { id: "llm", x: 520, y: 150, w: 200, label: "LLM provider", sub: "pinned model, temperature 0" },
  { id: "hf", x: 10, y: 150, w: 180, label: "Hugging Face Hub", sub: "pinned corpus, models, data" },
  { id: "gha", x: 10, y: 270, w: 180, label: "GitHub Actions", sub: "CI, deploy, daily certify" },
];
const EDGES: [string, string, string][] = [
  ["web", "api", "reports (reviewer token)"],
  ["api", "ec2", "evaluation calls (allowlisted)"],
  ["api", "neon", "runs, results, releases"],
  ["ec2", "llm", "answers, routing, judge"],
  ["hf", "ec2", "artefacts at build"],
  ["gha", "api", "deploy hook, release runs"],
];

function center(b: Box) {
  return { x: b.x + b.w / 2, y: b.y + 30 };
}

function Topology() {
  const byId = Object.fromEntries(BOXES.map((b) => [b.id, b]));
  return (
    <figure className="topology grid gap-4">
      <div className="topology-diagram">
        <svg role="img" aria-labelledby="topo-t topo-d" viewBox="0 0 730 340" className="h-auto w-full text-fg">
          <title id="topo-t">Deployment topology</title>
          <desc id="topo-d">{EDGES.map(([a, b, l]) => `${byId[a]!.label} to ${byId[b]!.label}: ${l}`).join("; ")}.</desc>
          <defs>
            <marker id="tarrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
              <path d="M0,0 L10,5 L0,10 z" fill="currentColor" />
            </marker>
          </defs>
          {EDGES.map(([a, b]) => {
            const p = center(byId[a]!);
            const q = center(byId[b]!);
            return <line key={`${a}-${b}`} x1={p.x} y1={p.y} x2={q.x} y2={q.y} stroke="currentColor" strokeOpacity={0.5} strokeWidth={1.5} markerEnd="url(#tarrow)" />;
          })}
          {BOXES.map((b) => (
            <g key={b.id}>
              <rect x={b.x} y={b.y} width={b.w} height={60} rx={8} className="fill-bg" stroke="currentColor" strokeWidth={1.5} />
              <text x={b.x + b.w / 2} y={b.y + 26} textAnchor="middle" fontSize={14} fontWeight={600} fill="currentColor">{b.label}</text>
              <text x={b.x + b.w / 2} y={b.y + 45} textAnchor="middle" fontSize={11} fill="currentColor" opacity={0.75}>{b.sub}</text>
            </g>
          ))}
        </svg>
      </div>
      <figcaption>
        <ul className="topology-connections text-sm">
          {EDGES.map(([a, b, l]) => (
            <li key={`${a}-${b}`}><strong>{byId[a]!.label} → {byId[b]!.label}</strong><span className="text-muted-fg">{l}</span></li>
          ))}
        </ul>
      </figcaption>
    </figure>
  );
}

export default function Architecture() {
  return (
    <>
      <PageHeader title="Architecture" kicker="Where everything runs, where the core ends, and what one run does" />
      <section className="flex flex-col gap-3">
        <h2>Deployment</h2>
        <Topology />
        <ul>
          <li>Vercel signs reviewers in with GitHub OAuth. It proxies reports to Render with the signed-in reviewer&apos;s short-lived token (15 minutes); the browser keeps only an httpOnly session cookie.</li>
          <li>Render runs the evalcore API and the plugins. Its runner key is scoped, and evaluation traffic may go only to the six allowlisted HTTPS target origins (SSRF protection).</li>
          <li>One EC2 instance runs the targets in Docker Compose behind Caddy: RAG bot, chatbot, ML target, assistant and the two echo targets. Every target requires an internal service key.</li>
          <li>Neon holds an <code>evalcore</code> schema (test sets, runs, results, releases, audit, conformance and test history) and an <code>assistant</code> schema (sessions and traces).</li>
          <li>GitHub Actions builds SHA-tagged images, deploys through AWS SSM with OIDC (no stored AWS keys), and certifies the live release after every deploy and daily.</li>
        </ul>
      </section>
      <section className="flex flex-col gap-3">
        <h2>Where the core ends and the plugins begin</h2>
        <ul>
          <li><strong>Core (<code>evalcore/</code>):</strong> test sets (versioning, checksum, review gate), the runner, decide (thresholds → certified), stats (p50/p95, bootstrap CI), report, API, CLI and release certification. It never imports a plugin or an app, and never names app concepts; <code>tests/test_architecture.py</code> enforces both.</li>
          <li><strong>Plugins (<code>plugins/rag</code>, <code>chat</code>, <code>ml</code>, <code>assistant</code>, <code>echo</code>):</strong> a connector (how to call the app) and checks (what to judge). They are discovered through the <code>evalcore.plugins</code> entry points: adding one is one line in <code>pyproject.toml</code> and no core edit.</li>
          <li><strong>Apps (<code>apps/</code>):</strong> the systems under test. Each is its own service, and the core only sees them through HTTP.</li>
          <li><strong>Extensions:</strong> conformance and history are read-only API routers loaded the same way (<code>evalcore.extensions</code>).</li>
        </ul>
      </section>
      <section className="flex flex-col gap-3">
        <h2>One evaluation run</h2>
        <RunFlow />
        <ol className="list-decimal pl-5">
          <li>Load the published test set and verify its checksum against the file and the database copy. A mismatch refuses the run (exit 2).</li>
          <li>For each case, the connector calls the target and records the output, the raw response and the latency (and TTFT for streaming).</li>
          <li>Every check runs inside the runner&apos;s try/except: a crash becomes <code>error</code>, never a silent pass.</li>
          <li>Run-level checks aggregate with seeded bootstrap CIs. N/A cases are excluded from the numbers and shown in the report.</li>
          <li>decide applies the thresholds from <code>configs/thresholds/&lt;plugin&gt;.yaml</code>: certified only if no required check fails or errors.</li>
          <li>Everything is stored with the dataset hash, target version, config hash and seed (and the evaluator&apos;s LLM model when one was used), then reported: run → failing check → failing case.</li>
        </ol>
      </section>
    </>
  );
}
