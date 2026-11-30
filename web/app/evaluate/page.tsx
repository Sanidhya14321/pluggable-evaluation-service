import type { Metadata } from "next";

import { EvaluateForm, type SetOption } from "@/components/evaluate-form";
import { PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { can, getViewerSafe } from "@/lib/identity";

export const metadata: Metadata = { title: "Evaluate your model" };
export const dynamic = "force-dynamic";

export default async function EvaluatePage() {
  const [{ viewer }, catalog] = await Promise.all([getViewerSafe(), api.catalog()]);
  // Only published, verified versions can be run; newest first within each set.
  const sets: SetOption[] = catalog.flatMap((entry) =>
    entry.versions
      .filter((v) => v.plugin && v.checksum && !v.error)
      .map((v) => ({ name: entry.name, version: v.version, cases: v.cases ?? 0, plugin: v.plugin! })),
  );
  return (
    <>
      <PageHeader title="Evaluate your model" kicker="Run a frozen, reviewed test set against your own endpoint">
        <p className="max-w-3xl text-sm text-muted-fg">
          Point evalcore at your RAG service, OpenAI-compatible chatbot or classifier. It runs the same checks and thresholds
          as the certified applications and gives you a certified / not certified verdict, with every failing check one click
          from its cases.
        </p>
      </PageHeader>
      <EvaluateForm sets={sets} signedIn={Boolean(viewer)} canRun={can(viewer, "runner")} />
    </>
  );
}
