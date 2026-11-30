import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { LiveStrip, OptionCards, RunFlow, latestRelease } from "@/components/landing";
import { Skeleton } from "@/components/ui/primitives";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: { absolute: "evalcore: certify AI applications with honest verdicts" },
  description:
    "One evaluation core certifies AI applications (a RAG bot, a scoped chatbot, tabular classifiers) against frozen, human-reviewed test sets, with pass / fail / N/A / error verdicts, confidence intervals and a two-click report.",
};

async function FailingCaseLink() {
  const rel = await latestRelease();
  const failing = rel instanceof Error || rel === null ? undefined : rel.components.find((c) => !c.certified && c.run_id);
  const href = failing ? `/runs/${failing.run_id}` : "/releases";
  return (
    <Link href={href} className="inline-block rounded-md bg-fg px-4 py-2 text-sm font-semibold text-bg! no-underline hover:opacity-90">
      See a failing case in two clicks
    </Link>
  );
}

const CTA = "inline-block rounded-md border border-border px-4 py-2 text-sm font-semibold text-fg no-underline hover:bg-muted";

export default function Home() {
  return (
    <div className="flex flex-col gap-10">
      <section aria-labelledby="hero" className="flex flex-col gap-4 pt-4">
        <h1 id="hero" className="text-3xl font-bold tracking-tight sm:text-4xl">
          Is this AI release good enough to ship?
        </h1>
        <p className="max-w-3xl text-lg">
          evalcore certifies AI applications against frozen, human-reviewed test sets. Every check says pass, fail, N/A or
          error, with its reason, its evidence and its uncertainty, and a reviewer reaches the failing case in two clicks.
        </p>
        <p className="max-w-3xl text-muted-fg">
          For teams shipping LLM and ML features who need a defensible yes or no, not a demo or one average score. One core,
          with a plugin per application type: a RAG bot, a scoped chatbot and tabular classifiers run on it today.
        </p>
        <div className="flex flex-wrap gap-3">
          <Suspense fallback={<span className={CTA}>See a failing case in two clicks</span>}>
            <FailingCaseLink />
          </Suspense>
          <Link href="/playground" className={CTA}>Try the assistant</Link>
          <Link href="/about#access" className={CTA}>Demo access</Link>
        </div>
      </section>

      <section aria-labelledby="status">
        <h2 id="status" className="mb-3 text-lg font-semibold">Live status</h2>
        <Suspense fallback={<Skeleton className="h-20 w-full" />}>
          <LiveStrip />
        </Suspense>
      </section>

      <section aria-labelledby="components">
        <h2 id="components" className="mb-3 text-lg font-semibold">The three applications under test</h2>
        <Suspense fallback={<Skeleton className="h-40 w-full" />}>
          <OptionCards />
        </Suspense>
      </section>

      <section aria-labelledby="how">
        <h2 id="how" className="mb-3 text-lg font-semibold">How a run works</h2>
        <RunFlow />
      </section>

      <section aria-labelledby="more" className="text-sm">
        <h2 id="more" className="mb-2 text-lg font-semibold">Read more</h2>
        <ul className="flex flex-wrap gap-x-6 gap-y-2">
          <li><Link href="/about/architecture">Architecture</Link></li>
          <li><Link href="/about/options">The three options</Link></li>
          <li><Link href="/about/stack">Stack and why</Link></li>
          <li><Link href="/about/decisions">Decisions and cuts</Link></li>
          <li><Link href="/about/conformance">Conformance to the brief</Link></li>
          <li><Link href="/dashboard">Dashboard</Link></li>
        </ul>
      </section>
    </div>
  );
}
