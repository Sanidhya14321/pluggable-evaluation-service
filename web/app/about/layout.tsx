import Link from "next/link";
import type { ReactNode } from "react";

const PAGES = [
  ["/about", "Overview"],
  ["/about/architecture", "Architecture"],
  ["/about/options", "Options A, B, C"],
  ["/about/stack", "Stack"],
  ["/about/decisions", "Decisions"],
  ["/about/conformance", "Conformance"],
] as const;

export default function AboutLayout({ children }: { children: ReactNode }) {
  return (
    <div className="grid min-w-0 gap-7 lg:grid-cols-[11rem_minmax(0,1fr)] lg:gap-10">
      <nav aria-label="About sections">
        <ul className="flex flex-wrap gap-1 border-b border-border pb-3 text-sm lg:sticky lg:top-24 lg:grid lg:border-b-0 lg:border-r lg:pr-3">
          {PAGES.map(([href, label]) => (
            <li key={href}>
              <Link href={href} className="inline-flex min-h-10 items-center rounded-lg px-3 font-medium text-fg no-underline hover:bg-muted">{label}</Link>
            </li>
          ))}
        </ul>
      </nav>
      <article className="flex min-w-0 max-w-4xl flex-col gap-6 [&_h2]:text-xl [&_h2]:font-semibold [&_h3]:font-semibold [&_li]:my-1 [&_p]:leading-relaxed [&_ul]:list-disc [&_ul]:pl-5">
        {children}
      </article>
    </div>
  );
}
