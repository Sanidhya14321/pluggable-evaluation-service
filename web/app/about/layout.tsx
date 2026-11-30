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
    <div className="flex flex-col gap-6">
      <nav aria-label="About sections">
        <ul className="flex flex-wrap gap-x-4 gap-y-1 border-b border-border pb-2 text-sm">
          {PAGES.map(([href, label]) => (
            <li key={href}>
              <Link href={href}>{label}</Link>
            </li>
          ))}
        </ul>
      </nav>
      <article className="flex max-w-4xl flex-col gap-6 [&_h2]:text-xl [&_h2]:font-semibold [&_h3]:font-semibold [&_li]:my-1 [&_p]:leading-relaxed [&_ul]:list-disc [&_ul]:pl-5">
        {children}
      </article>
    </div>
  );
}
