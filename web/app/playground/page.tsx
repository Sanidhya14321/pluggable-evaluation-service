import type { Metadata } from "next";

import { Playground } from "@/components/playground";
import { PageHeader } from "@/components/ui/primitives";

import { QueryProvider } from "../providers";

export const metadata: Metadata = { title: "Playground" };

export default function PlaygroundPage() {
  return (
    <>
      <PageHeader title="Assistant playground" kicker="Company policies, bank account and card questions, income-band estimates" />
      <QueryProvider>
        <Playground />
      </QueryProvider>
    </>
  );
}
