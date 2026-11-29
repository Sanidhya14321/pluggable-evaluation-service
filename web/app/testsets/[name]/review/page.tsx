import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { PageSkeleton } from "@/components/states";

import { ReviewQueue } from "@/components/review-queue";
import { PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { can, getViewerSafe } from "@/lib/identity";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ name: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: `Review ${decodeURIComponent((await params).name)}` };
}

export default async function ReviewPage({ params }: Props) {
  const name = decodeURIComponent((await params).name);
  const [draft, { viewer }] = await Promise.all([api.draft(name), getViewerSafe()]);
  const reviewer = viewer ? { login: viewer.login, canReview: can(viewer, "reviewer") } : null;
  return (
    <>
      <nav aria-label="Breadcrumb" className="mb-2 text-sm">
        <Link href="/testsets">← Test sets</Link>
      </nav>
      <PageHeader title={<span className="font-mono break-all">{draft.name}</span>} kicker="Review queue">
        <p className="text-sm text-muted-fg">
          Draft of {draft.plugin} cases{draft.parent_version ? `, forked from v${draft.parent_version}` : ""}.{" "}
          {draft.counts.reviewed} of {draft.counts.cases} reviewed.
        </p>
      </PageHeader>
      <Suspense fallback={<PageSkeleton rows={3} />}>
        <ReviewQueue draft={draft} reviewer={reviewer} />
      </Suspense>
    </>
  );
}
