"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { cx } from "./ui/primitives";

const LINKS = [
  ["/", "Home"],
  ["/dashboard", "Dashboard"],
  ["/releases", "Releases"],
  ["/runs", "Runs"],
  ["/testsets", "Test sets"],
  ["/playground", "Playground"],
  ["/history", "History"],
  ["/quality", "Quality"],
  ["/conformance", "Conformance"],
  ["/about", "About"],
] as const;

export function NavLinks() {
  const path = usePathname();
  return (
    <ul className="flex flex-wrap gap-1 text-sm">
      {LINKS.map(([href, label]) => {
        const active = href === "/" ? path === "/" : path.startsWith(href);
        return (
          <li key={href}>
            <Link
              href={href}
              aria-current={active ? "page" : undefined}
              className={cx(
                "inline-block rounded-md px-2.5 py-1.5 text-fg no-underline hover:bg-muted",
                active && "bg-muted font-semibold",
              )}
            >
              {label}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
