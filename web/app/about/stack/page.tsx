import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/primitives";

export const metadata: Metadata = {
  title: "Stack",
  description: "Every layer of the stack, why it was chosen against the brief and real constraints, and what else was considered.",
};

const ROWS: [string, string, string, string][] = [
  ["API", "FastAPI", "Typed request models give the bounded-input rules (unknown fields rejected) for free, and the OpenAPI schema generates the frontend's types, so an API change fails the build instead of rendering a wrong number.", "Flask (no typed schema), Django (more than needed)"],
  ["Persistence", "SQLModel + Neon Postgres (SQLite locally)", "One model for validation and tables; SQLite keeps local runs and tests at zero setup. Neon's free Postgres is serverless, so an idle demo costs nothing, and the same SQL runs on both.", "Supabase, RDS (always-on cost)"],
  ["Frontend", "Next.js + Tailwind + Radix/CVA (shadcn-style) on Vercel", "Server components keep the evalcore URL and tokens on the server (BFF). The report must be accessible (axe-clean) and readable at 375 px, which these primitives make cheap. Vercel deploys from git with previews.", "Jinja only (kept as the legacy /ui), SPA + public API (exposes tokens)"],
  ["evalcore hosting", "Render (free web service)", "A Python web service from a Blueprint (render.yaml) with a deploy hook from CI. The free tier's cold starts are acceptable for a review demo; CI warms the stack before certifying.", "Fly.io, Railway"],
  ["Targets", "EC2 + Docker Compose + Caddy", "Five services with ONNX models and embeddings exceed free-tier memory on PaaS. One small VM runs them all; Caddy gives HTTPS per origin, so evalcore can allowlist exactly six origins. Deploys use SSM with OIDC, with no stored AWS keys.", "One Render service per target (memory limits), Kubernetes (overkill)"],
  ["Artefacts", "Hugging Face Hub (pinned revisions)", "The corpus, models and Adult data are fetched by pinned revision and sha256 at build time, which keeps images reproducible and keeps data out of git.", "Git LFS, S3"],
  ["Retrieval", "fastembed bge-small (ONNX) + BM25 + reciprocal rank fusion", "Runs on CPU in a small container. Dense retrieval catches paraphrase and BM25 catches exact policy terms; RRF fuses ranks without tuning score scales. Everything is deterministic.", "OpenAI embeddings (cost, network), a vector DB (unneeded at this size)"],
  ["LLM", "One pinned model (LLM_MODEL), temperature 0, disk cache", "Reproducibility (brief rule): the same input gives the same output, the cache is keyed on (model, messages). The evaluator's model is recorded on the runs that use it (chat judge and simulated user); RAG runs carry the bot's model in each raw response. Older runs predate the recording. One configuration serves every component.", "Per-service models (harder to reason about)"],
  ["ML models", "HistGradientBoosting (calibrated) + logistic regression", "The brief's pair: a strong non-linear model and a transparent baseline. Isotonic calibration on validation keeps ECE honest. The numbers decided which certifies.", "XGBoost (extra dependency, same story)"],
  ["Uncertainty", "Seeded percentile bootstrap (n = 1000)", "Works for any metric (AUC, rates), is seeded so reruns match, and makes low-confidence flags possible.", "BCa (more complex), normal approximation (wrong for small n)"],
  ["CI/CD", "GitHub Actions", "Tests, lint, security scans, e2e and axe on every push; deploys by SHA; certification after deploy and daily; conformance gate. Actions are pinned to commit SHAs.", "Render/Vercel build hooks alone (no gate)"],
  ["E2E", "Playwright + axe", "Proves the two-click path and accessibility in a real browser, against a seeded stack with no LLM, so it is deterministic.", "Cypress"],
  ["Auth", "GitHub OAuth (Auth.js) for people, salted scoped API keys for machines", "Reviewers already have GitHub. Roles live in evalcore, not in the browser, and every write checks them on the server. Keys are hashed with a salt and revocable.", "Magic links (email infrastructure), shared passwords"],
];

export default function Stack() {
  return (
    <>
      <PageHeader title="Stack, and why" kicker="Each choice tied to a brief requirement or a real constraint (memory, cold starts, reproducibility, cost)" />
      <div className="table-region rounded-xl border border-border">
        <table role="table" className="responsive-table w-full text-left text-sm">
          <caption className="sr-only">Technology choices with reasons and alternatives</caption>
          <thead role="rowgroup" className="bg-muted text-xs text-muted-fg uppercase">
            <tr role="row">
              <th role="columnheader" scope="col" className="px-3 py-2">Layer</th>
              <th role="columnheader" scope="col" className="px-3 py-2">Choice</th>
              <th role="columnheader" scope="col" className="px-3 py-2">Why</th>
              <th role="columnheader" scope="col" className="px-3 py-2">Alternatives considered</th>
            </tr>
          </thead>
          <tbody role="rowgroup" className="divide-y divide-border align-top">
            {ROWS.map(([layer, choice, why, alt]) => (
              <tr role="row" key={layer}>
                <th role="rowheader" scope="row" data-wide className="px-3 py-2 font-semibold">{layer}</th>
                <td role="cell" data-label="Choice" className="px-3 py-2">{choice}</td>
                <td role="cell" data-label="Why" data-wide className="px-3 py-2">{why}</td>
                <td role="cell" data-label="Alternatives considered" data-wide className="px-3 py-2 text-muted-fg">{alt}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
