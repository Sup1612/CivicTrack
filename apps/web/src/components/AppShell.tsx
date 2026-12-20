"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

const NAV = [
  { href: "/", label: "Map" },
  { href: "/tickets/0b8e6a3e-5d0a-4a7e-9a52-3c1f4e8a0001", label: "Tickets" },
  { href: "/audits", label: "Audits" },
  { href: "/decisions", label: "Decisions" },
  { href: "/blind-spots", label: "Blind spots" },
  { href: "/verify", label: "Verify" },
];

export function AppShell({ children }: { children: ReactNode }) {
  const path = usePathname() ?? "/";
  return (
    <div className="min-h-dvh flex flex-col bg-[var(--sheet)] text-[var(--ink)]">
      <header className="sticky top-0 z-40 flex flex-wrap items-center gap-3 border-b border-[var(--rule)] bg-[color-mix(in_srgb,var(--sheet-raised)_92%,transparent)] px-4 py-2.5 backdrop-blur-md sm:px-5">
        <Link
          href="/"
          className="flex items-center gap-2 font-[family-name:var(--font-display)] text-[1.05rem] font-bold tracking-tight text-[var(--ink)] no-underline"
        >
          <span
            className="inline-block h-[18px] w-[18px] rounded"
            style={{
              background:
                "linear-gradient(135deg, var(--contour) 0%, var(--water) 100%)",
            }}
            aria-hidden
          />
          CivicTrack
        </Link>
        <nav className="flex flex-1 flex-wrap gap-1" aria-label="Primary">
          {NAV.map((item) => {
            const active =
              item.href === "/"
                ? path === "/"
                : path.startsWith("/" + item.href.split("/")[1]);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`rounded-[var(--radius-chip)] px-2.5 py-1.5 text-[0.8125rem] font-medium no-underline transition-colors ${
                  active
                    ? "bg-[color-mix(in_srgb,var(--contour)_14%,transparent)] text-[var(--ink)]"
                    : "text-[var(--ink-soft)] hover:bg-[color-mix(in_srgb,var(--rule)_45%,transparent)] hover:text-[var(--ink)]"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
        <span className="ml-auto rounded-[var(--radius-chip)] border border-[var(--rule)] px-2 py-0.5 text-[0.65rem] font-semibold uppercase tracking-wider text-[var(--ink-soft)]">
          fixtures
        </span>
      </header>
      <div className="flex-1">{children}</div>
    </div>
  );
}
