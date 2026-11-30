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
      <QueryProvider>
        <Playground signedIn={Boolean(viewer)} />
      </QueryProvider>
    </>
  );
}
