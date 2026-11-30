import { BadgeCheck, FileLock2, MousePointerClick } from "lucide-react";

export const REPO_URL = "https://github.com/Sanidhya14321/pluggable-evaluation-service";

const POINTS = [
  {
    icon: BadgeCheck,
    title: "Certify, don't guess",
    body: "Each AI app (RAG bot, scoped chatbot, tabular classifiers) runs against a frozen test set. Thresholds decide: certified or not.",
  },
  {
    icon: MousePointerClick,
    title: "Two clicks to the cause",
    body: "Release → failing check → failing case, with the reason in plain words and the raw evidence beside it.",
  },
  {
    icon: FileLock2,
    title: "Honest numbers",
    body: "Four verdicts only (pass, fail, N/A, error). N/A is never 0, errors count as failures, intervals and low-confidence flags are shown.",
  },
] as const;

/** What evalcore is, in one screen: used on the dashboard and the sign-in page. */
export function About({ compact = false }: { compact?: boolean }) {
  return (
    <section aria-labelledby="about-h" className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 id="about-h" className={compact ? "text-base font-semibold" : "text-lg font-semibold"}>
          One evaluation core, three AI apps under test
        </h2>
        <p className="max-w-3xl text-sm text-muted-fg">
          evalcore runs versioned, checksummed test sets against live AI applications and decides whether each release
          can ship. Plugins add new app types without touching the core.
        </p>
      </div>
      <ul className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {POINTS.map(({ icon: Icon, title, body }) => (
          <li key={title} className="flex gap-3 rounded-lg border border-border bg-card p-3">
            <Icon aria-hidden="true" className="mt-0.5 size-5 shrink-0 text-link" />
            <div>
              <p className="text-sm font-medium">{title}</p>
              <p className="text-sm text-muted-fg">{body}</p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
