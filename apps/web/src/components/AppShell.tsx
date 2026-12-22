"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { isManager, login, setSession } from "@/lib/api";
import { useRegion, useSession } from "@/lib/hooks";

const MANAGER_NAV = [
  { href: "/", label: "Overview" },
  { href: "/complaints", label: "Complaints" },
  { href: "/assets", label: "Assets & QR" },
  { href: "/team", label: "Team" },
  { href: "/coverage", label: "Coverage gaps" },
];
const TECH_NAV = [{ href: "/jobs", label: "My jobs" }];

function Brand({ sub }: { sub?: string }) {
  return (
    <Link href="/" className="flex items-center gap-2.5 text-[var(--ink)] no-underline">
      <span className="grid h-8 w-8 place-items-center rounded-lg bg-[#0f3d5c] text-sm font-bold text-white" aria-hidden>
        CT
      </span>
      <span className="leading-tight">
        <span className="block font-[family-name:var(--font-display)] text-[1rem] font-bold tracking-tight">
          CivicTrack <span className="font-medium text-[var(--ink-soft)]">Service Desk</span>
        </span>
        {sub && <span className="block text-[0.7rem] text-[var(--ink-soft)]">{sub}</span>}
      </span>
    </Link>
  );
}

function LoginForm() {
  const [username, setU] = useState("");
  const [password, setP] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await login(username.trim(), password);
    } catch (x) {
      setErr((x as Error).message === "bad credentials" ? "Wrong username or password." : (x as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="grid min-h-dvh place-items-center bg-[var(--sheet)] px-4">
      <form onSubmit={submit} className="ct-card w-full max-w-sm space-y-4 p-6 shadow-sm">
        <Brand />
        <p className="text-sm text-[var(--ink-soft)]">Sign in with your staff or technician account.</p>
        <label className="block text-sm font-medium">
          Username
          <input className="ct-input mt-1" value={username} onChange={(e) => setU(e.target.value)} autoComplete="username" required />
        </label>
        <label className="block text-sm font-medium">
          Password
          <input className="ct-input mt-1" type="password" value={password} onChange={(e) => setP(e.target.value)}
            autoComplete="current-password" required />
        </label>
        {err && <p className="text-sm text-red-700">{err}</p>}
        <button className="ct-btn w-full" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const path = usePathname() ?? "/";
  const session = useSession();
  const region = useRegion();
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  if (!mounted) return null;
  if (path.startsWith("/verify")) return <>{children}</>; // public evidence-pack checker
  if (!session) return <LoginForm />;

  const nav = isManager(session.role) ? MANAGER_NAV : TECH_NAV;
  return (
    <div className="flex min-h-dvh flex-col bg-[var(--sheet)] text-[var(--ink)]">
      <header className="sticky top-0 z-40 flex flex-wrap items-center gap-4 border-b border-[var(--rule)] bg-white/95 px-4 py-2.5 backdrop-blur sm:px-6">
        <Brand sub={region ? `${region.name} · ${region.block.name}, ${region.district.name}` : undefined} />
        <nav className="flex flex-1 flex-wrap gap-1" aria-label="Primary">
          {nav.map((item) => {
            const active = item.href === "/" ? path === "/" : path.startsWith(item.href);
            return (
              <Link key={item.href} href={item.href}
                className={`rounded-md px-3 py-1.5 text-[0.85rem] font-medium no-underline transition-colors ${
                  active ? "bg-[#0f3d5c] text-white" : "text-[var(--ink-soft)] hover:bg-slate-100 hover:text-[var(--ink)]"}`}>
                {item.label}
              </Link>
            );
          })}
        </nav>
        <div className="ml-auto flex items-center gap-3 text-sm">
          <span className="text-[var(--ink-soft)]">
            {session.username} · <span className="capitalize">{session.role.replace("_", " ")}</span>
          </span>
          <button type="button" className="ct-btn-ghost" onClick={() => setSession(null)}>Sign out</button>
        </div>
      </header>
      <div className="flex-1">{isManager(session.role) || path.startsWith("/jobs") ? children : <TechRedirect />}</div>
    </div>
  );
}

function TechRedirect() {
  useEffect(() => { window.location.replace("/jobs"); }, []);
  return null;
}
