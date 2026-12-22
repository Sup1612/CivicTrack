"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo } from "react";
import { COLORS, RegionMap, stateColor, type MapPoint } from "@/components/RegionMap";
import { PageHeader, StatusPill } from "@/components/StatusPill";
import type { Asset, Ticket } from "@/lib/api";
import { useApi, useRegion } from "@/lib/hooks";
import { ASSET_CLASSES, FAULTS, OPEN_STATES, STATE_LABEL, shortId, when } from "@/lib/labels";

export default function Overview() {
  const region = useRegion();
  const router = useRouter();
  const assets = useApi<{ items: Asset[] }>(region ? `/v1/assets?panchayat_id=${region.id}&limit=1000` : null, 15000);
  const tickets = useApi<{ items: Ticket[] }>("/v1/tickets?limit=1000", 10000);

  const open = useMemo(() => {
    const m = new Map<string, Ticket>();
    for (const t of tickets.data?.items ?? []) if (OPEN_STATES.includes(t.state) && !m.has(t.asset_id)) m.set(t.asset_id, t);
    return m;
  }, [tickets.data]);

  const points: MapPoint[] = useMemo(
    () =>
      (assets.data?.items ?? []).map((a) => {
        const t = open.get(a.id);
        return {
          id: a.id, lon: a.geom.lon, lat: a.geom.lat, color: t ? stateColor(t.state) : COLORS.ok, emphasis: !!t,
          title: a.name,
          subtitle: `${ASSET_CLASSES[a.asset_class] ?? a.asset_class} · ${t ? STATE_LABEL[t.state] : "No open complaint"}`,
        };
      }),
    [assets.data, open],
  );

  const all = tickets.data?.items ?? [];
  const count = (states: string[]) => all.filter((t) => states.includes(t.state)).length;
  const kpis = [
    { label: "Assets", value: assets.data?.items.length ?? 0, href: "/assets" },
    { label: "Open complaints", value: count(OPEN_STATES), href: "/complaints" },
    { label: "Awaiting assignment", value: count(["REPORTED", "TRIAGED", "REOPENED"]), href: "/complaints?filter=unassigned" },
    { label: "In repair", value: count(["ASSIGNED", "IN_REPAIR"]), href: "/complaints?filter=repair" },
    { label: "Awaiting confirmation", value: count(["CLAIMED_FIXED", "VERIFYING"]), href: "/complaints?filter=verifying" },
    { label: "Resolved", value: count(["VERIFIED_CLOSED", "UNVERIFIED_CLOSED"]), href: "/complaints?filter=closed" },
  ];
  const assetName = new Map((assets.data?.items ?? []).map((a) => [a.id, a.name]));

  if (!region) return <main className="p-8 text-sm text-[var(--ink-soft)]">Loading region…</main>;
  return (
    <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
      <PageHeader title={region.name} actions={<Link href="/assets?add=1" className="ct-btn no-underline">+ Add asset</Link>}>
        {region.block.name}, {region.district.name}. Every asset, complaint and repair on this page was entered through
        the Service Desk or the citizen app.
      </PageHeader>

      <section className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {kpis.map((k) => (
          <Link key={k.label} href={k.href} className="ct-card p-3 no-underline hover:shadow-sm">
            <div className="text-2xl font-semibold tabular-nums text-[var(--ink)]">{k.value}</div>
            <div className="text-xs text-[var(--ink-soft)]">{k.label}</div>
          </Link>
        ))}
      </section>

      <div className="grid gap-5 lg:grid-cols-[1fr_340px]">
        <div>
          <RegionMap region={region} points={points} onPointClick={(id) => {
            const t = open.get(id);
            router.push(t ? `/complaints/${t.id}` : `/assets?focus=${id}`);
          }} />
          <div className="mt-2 flex flex-wrap gap-4 text-xs text-[var(--ink-soft)]">
            {[[COLORS.ok, "Working"], [COLORS.open, "Complaint open"], [COLORS.working, "Technician working"],
              [COLORS.verifying, "Fix awaiting confirmation"]].map(([c, l]) => (
              <span key={l} className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full" style={{ background: c }} />{l}</span>
            ))}
            <span className="flex items-center gap-1.5"><span className="h-0 w-5 border-t-2 border-dashed border-[#d6332a]" />Region boundary (approximate)</span>
          </div>
        </div>

        <aside className="ct-card flex max-h-[600px] flex-col p-0">
          <div className="flex items-center justify-between border-b border-[var(--rule)] px-4 py-3">
            <h2 className="text-sm font-semibold">Latest complaints</h2>
            <Link href="/complaints" className="text-xs">All →</Link>
          </div>
          <div className="flex-1 overflow-y-auto">
            {all.length === 0 && (
              <p className="p-4 text-sm text-[var(--ink-soft)]">
                No complaints yet. Add an asset, download its QR code, and submit a complaint from the citizen app.
              </p>
            )}
            {all.slice(0, 25).map((t) => (
              <Link key={t.id} href={`/complaints/${t.id}`} className="block border-b border-[var(--rule)] px-4 py-3 no-underline hover:bg-slate-50">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-[var(--ink)]">{assetName.get(t.asset_id) ?? "Asset"}</span>
                  <StatusPill state={t.state} />
                </div>
                <div className="mt-0.5 text-xs text-[var(--ink-soft)]">
                  #{shortId(t.id)} · {FAULTS[t.fault_code ?? ""] ?? "Reported problem"} · {when(t.opened_at)}
                </div>
              </Link>
            ))}
          </div>
        </aside>
      </div>
    </main>
  );
}
