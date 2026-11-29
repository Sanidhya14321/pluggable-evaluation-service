import { Inbox, ServerCrash } from "lucide-react";
import type { ReactNode } from "react";

import { RetryButton } from "./client-bits";
import { Card, Skeleton } from "./ui/primitives";

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <Card className="flex flex-col items-start gap-2">
      <Inbox aria-hidden="true" className="size-6 text-muted-fg" />
      <h2 className="font-semibold">{title}</h2>
      {children ? <div className="text-sm text-muted-fg">{children}</div> : null}
    </Card>
  );
}

export function ErrorState({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <Card role="alert" className="flex flex-col items-start gap-3 border-fail-fg">
      <ServerCrash aria-hidden="true" className="size-6 text-fail-fg" />
      <h2 className="font-semibold">This view could not be loaded</h2>
      <p className="text-sm break-words text-muted-fg">
        {error.message || "Unexpected error."}
        {error.digest ? ` (ref ${error.digest})` : ""}
      </p>
      <RetryButton reset={reset} />
    </Card>
  );
}

export function PageSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="flex flex-col gap-4">
      <Skeleton className="h-8 w-2/3" />
      <Skeleton className="h-20 w-full" />
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-10 w-full" />
      ))}
      <span className="sr-only">Loading…</span>
    </div>
  );
}
