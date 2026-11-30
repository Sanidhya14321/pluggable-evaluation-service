"use client";

import { ChevronDown, Menu, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useRef } from "react";

const PRIMARY = [
  ["/dashboard", "Dashboard"],
  ["/evaluate", "Evaluate"],
  ["/releases", "Releases"],
  ["/runs", "Runs"],
  ["/testsets", "Test sets"],
  ["/playground", "Playground"],
] as const;

const SECONDARY = [
  ["/history", "History"],
  ["/quality", "Quality"],
  ["/conformance", "Conformance"],
  ["/about", "About"],
] as const;

export function NavLinks() {
  const path = usePathname();
  const isActive = (href: string) => path === href || path.startsWith(`${href}/`);
  const disclosure = useRef<HTMLDetailsElement>(null);
  const summary = useRef<HTMLElement>(null);

  const links = (items: ReadonlyArray<readonly [string, string]>, close = false) => items.map(([href, label]) => (
    <li key={href}>
      <Link
        href={href}
        aria-current={isActive(href) ? "page" : undefined}
        className="nav-link"
        onClick={close ? () => { if (disclosure.current) disclosure.current.open = false; } : undefined}
      >
        {label}
      </Link>
    </li>
  ));

  return (
    <nav aria-label="Main" className="site-nav">
      <ul className="nav-primary">{links(PRIMARY)}</ul>
      <details
        ref={disclosure}
        className="nav-disclosure"
        onBlur={(event) => {
          if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape" && event.currentTarget.open) {
            event.currentTarget.open = false;
            summary.current?.focus();
          }
        }}
      >
        <summary ref={summary} className="nav-toggle" data-active={SECONDARY.some(([href]) => isActive(href))}>
          <span className="nav-more">More <ChevronDown aria-hidden="true" className="size-4" /></span>
          <span className="nav-mobile-label"><Menu aria-hidden="true" className="nav-open size-5" /><X aria-hidden="true" className="nav-close size-5" /> Menu</span>
        </summary>
        <div className="nav-panel">
          <ul className="nav-mobile-primary">{links(PRIMARY, true)}</ul>
          <ul>{links(SECONDARY, true)}</ul>
        </div>
      </details>
    </nav>
  );
}
