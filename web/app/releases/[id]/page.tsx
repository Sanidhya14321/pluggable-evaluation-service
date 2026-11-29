import type { Metadata } from "next";

import { Checksum } from "@/components/client-bits";
import { CertifiedBanner } from "@/components/honesty";
import { ComponentRow } from "@/components/release";
import { Facts, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/format";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: `Release ${(await params).id}` };
}

export default async function ReleasePage({ params }: Props) {
  const { id } = await params;
  const rel = await api.release(id);
  const failing = rel.components.filter((c) => !c.certified);
  const order = [...failing, ...rel.components.filter((c) => c.certified)];
  return (
    <>
      <PageHeader title={rel.name} kicker={`Release ${rel.id}`}>
        <CertifiedBanner certified={rel.certified} reason={rel.reason} what="Release" />
      </PageHeader>
      <div className="mb-6">
        <Facts
          items={[
            ["Created", fmtTime(rel.created_at)],
            ["Manifest hash", <Checksum key="m" value={rel.manifest_hash} />],
            ["Components", `${rel.components.length} (${failing.length} not certified)`],
          ]}
        />
      </div>
      <h2 className="mb-3 text-lg font-semibold">Components, not certified first</h2>
      <ul className="flex flex-col gap-4">
        {order.map((c) => (
          <li key={c.name}>
            <ComponentRow c={c} />
          </li>
        ))}
      </ul>
    </>
  );
}
