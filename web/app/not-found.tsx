import Link from "next/link";

import { EmptyState } from "@/components/states";

export default function NotFound() {
  return (
    <EmptyState title="Not found">
      <p>
        That release, run, check or case does not exist. <Link href="/">Back to the dashboard</Link>.
      </p>
    </EmptyState>
  );
}
