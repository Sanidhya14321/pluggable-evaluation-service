import { ArrowRight } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { EvaluatorAccuracy } from "@/components/evaluator-accuracy";
import { HowToUse, KnowledgeGrid, TargetsAndScores, TestHealth } from "@/components/home-sections";
import { LiveStrip, OptionCards, RunFlow, latestRelease } from "@/components/landing";
import { Button, Skeleton } from "@/components/ui/primitives";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: { absolute: "evalcore: certify AI applications with honest verdicts" },
  description: "Certify AI applications against frozen, reviewed test sets. Trace every verdict to the checks and cases behind it.",
};

async function FailingCaseLink() {
  const rel = await latestRelease();
  const failing = rel instanceof Error || rel === null ? undefined : rel.components.find((c) => !c.certified && c.run_id);
  return (
    <Button variant="primary" asChild>
      <Link href={failing ? `/runs/${failing.run_id}` : "/releases"} className="no-underline">
        See a failing case in two clicks <ArrowRight aria-hidden="true" className="size-4 shrink-0" />
      </Link>
    </Button>
  );
}

export default function Home() {
  return (
    <div className="home-layout">
      <section aria-labelledby="hero" className="home-hero">
        <div className="grid min-w-0 gap-5">
          <h1 id="hero">Is this AI release good enough to ship?</h1>
          <p className="max-w-[48ch] text-base leading-relaxed text-muted-fg sm:text-lg">
            Certify AI applications against frozen, reviewed test sets. Every verdict links to the checks and cases behind it.
          </p>
          <div className="flex flex-wrap gap-2.5">
            <Suspense fallback={<Skeleton className="h-10 w-64 max-w-full" />}>
              <FailingCaseLink />
            </Suspense>
            <Button asChild><Link href="/evaluate" className="no-underline">Evaluate your model</Link></Button>
            <Button asChild><Link href="/playground" className="no-underline">Try the assistant</Link></Button>
          </div>
          <Link href="/about#access" className="w-fit text-sm font-semibold">Demo access</Link>
        </div>
        <Suspense fallback={<Skeleton className="min-h-48 w-full" />}>
          <LiveStrip />
        </Suspense>
      </section>

      <section aria-labelledby="components" className="grid gap-4 sm:gap-6">
        <h2 id="components" className="home-section-heading">Applications under test</h2>
        <Suspense fallback={<Skeleton className="h-40 w-full" />}>
          <OptionCards />
        </Suspense>
      </section>

      <section aria-labelledby="use" className="grid gap-4 sm:gap-6">
        <h2 id="use" className="home-section-heading">How to use it</h2>
        <HowToUse />
      </section>

      <section aria-labelledby="targets" className="grid gap-4 sm:gap-6">
        <h2 id="targets" className="home-section-heading">Targets and latest scores</h2>
        <Suspense fallback={<Skeleton className="h-72 w-full" />}>
          <TargetsAndScores />
        </Suspense>
      </section>

      <section aria-labelledby="accuracy" className="grid gap-4 sm:gap-6">
        <h2 id="accuracy" className="home-section-heading">How accurate is the evaluator?</h2>
        <Suspense fallback={<Skeleton className="h-72 w-full" />}>
          <EvaluatorAccuracy />
        </Suspense>
      </section>

      <section aria-labelledby="tests" className="grid gap-4 sm:gap-6">
        <h2 id="tests" className="home-section-heading">Test suites</h2>
        <Suspense fallback={<Skeleton className="h-28 w-full" />}>
          <TestHealth />
        </Suspense>
        <Link href="/quality" className="w-fit text-sm font-semibold">Pass rate history and flaky tests →</Link>
      </section>

      <section aria-labelledby="built" className="grid gap-4 sm:gap-6">
        <h2 id="built" className="home-section-heading">What it is built on, and why</h2>
        <KnowledgeGrid />
      </section>

      <section aria-labelledby="how" className="grid gap-4 sm:gap-6">
        <h2 id="how" className="home-section-heading">How a run works</h2>
        <RunFlow />
      </section>

      <section aria-labelledby="more" className="grid gap-3 border-t border-border pt-5">
        <h2 id="more" className="home-section-heading">Explore the project</h2>
        <ul className="flex flex-wrap gap-x-5 gap-y-3 text-sm">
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
