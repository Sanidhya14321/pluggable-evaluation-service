import type { Metadata } from "next";

import { Playground } from "@/components/playground";
import { PageHeader } from "@/components/ui/primitives";
import { getViewerSafe } from "@/lib/identity";

import { QueryProvider } from "../providers";

export const metadata: Metadata = { title: "Playground" };
export const dynamic = "force-dynamic";

export default async function PlaygroundPage() {
  const { viewer } = await getViewerSafe();
  return (
    <>
      <PageHeader title="Assistant playground" kicker="Company policies, bank account and card questions, income-band estimates">
        <p className="max-w-3xl text-sm text-muted-fg">
          One assistant over the three certified services: it looks up policies (RAG), answers account and card questions
          (scoped chatbot) and gives income-band estimates (ML). Each reply links to its trace: route, tool calls,
          citations and guardrail decisions.
        </p>
      </PageHeader>
      <p className="mb-4 rounded-md border border-border bg-muted px-3 py-2 text-sm" data-label="fictional-by-necessity">
        <strong>Northwind Bank is a fictional bank, real customer questions.</strong> The bank&apos;s FAQ answers and
        company policies are fictional, because a real bank&apos;s fees and a real employer&apos;s policies are not ours to
        republish. The customer questions the bot is tested on are real (BANKING77 and CLINC150), and the income
        estimate is a model trained on the real UCI Adult census data.
      </p>
      <QueryProvider>
        <Playground signedIn={Boolean(viewer)} />
      </QueryProvider>
    </>
  );
}
