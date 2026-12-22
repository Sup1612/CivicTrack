"use client";

import { useMemo } from "react";
import { COLORS, RegionMap, type MapPoint } from "@/components/RegionMap";
import { PageHeader } from "@/components/StatusPill";
import type { Asset, GeoPoint } from "@/lib/api";
import { useApi, useRegion } from "@/lib/hooks";
import { ASSET_CLASSES, when } from "@/lib/labels";

interface Sample {
  geometry: { type: "Point"; coordinates: [number, number] };
  properties: { works: boolean | null; bars_reported: number | null; effective_type: string | null; t_bucket: string | null; cell_id: string };
}

const NEAR_M = 150;

function metres(a: GeoPoint, b: GeoPoint): number {
  const R = 6371000, r = Math.PI / 180;
  const h = Math.sin(((b.lat - a.lat) * r) / 2) ** 2 +
    Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(((b.lon - a.lon) * r) / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

export default function CoveragePage() {
  const region = useRegion();
  const samples = useApi<{ features: Sample[] }>(region ? `/v1/reach/signal-samples?bbox=${region.bbox.join(",")}` : null, 15000);
  const assets = useApi<{ items: Asset[] }>(region ? `/v1/assets?panchayat_id=${region.id}&limit=1000` : null);
  const feats = useMemo(() => samples.data?.features ?? [], [samples.data]);

  // One 50 m square per sample cell: "no signal" wins if anyone reported none there.
  const cells = useMemo(() => {
    const m = new Map<string, { lon: number; lat: number; bad: number; good: number; last: string | null }>();
    for (const f of feats) {
      const [lon, lat] = f.geometry.coordinates;
      const c = m.get(f.properties.cell_id) ?? { lon, lat, bad: 0, good: 0, last: null };
      if (f.properties.works) c.good++;
      else c.bad++;
      c.last = c.last && f.properties.t_bucket && c.last > f.properties.t_bucket ? c.last : f.properties.t_bucket;
      m.set(f.properties.cell_id, c);
    }
    return [...m.entries()].map(([id, c]) => ({ id, ...c }));
  }, [feats]);
  const blind = cells.filter((c) => c.bad > c.good);

  const zones = cells.map((c) => ({
    id: c.id, lon: c.lon, lat: c.lat, radius_m: 45, color: c.bad > c.good ? "#dc2626" : c.bad ? "#f59e0b" : "#16a34a",
  }));
  const atRisk = (assets.data?.items ?? []).filter((a) => blind.some((b) => metres(a.geom, b) <= NEAR_M));
  const points: MapPoint[] = (assets.data?.items ?? []).map((a) => ({
    id: a.id, lon: a.geom.lon, lat: a.geom.lat, title: a.name, subtitle: ASSET_CLASSES[a.asset_class],
    color: atRisk.includes(a) ? COLORS.open : COLORS.asset, emphasis: atRisk.includes(a),
  }));

  if (!region) return <main className="p-8 text-sm">Loading…</main>;
  return (
    <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
      <PageHeader title="Coverage gaps">
        Places where people could not reach the mobile network. Citizens add these from the citizen app (“Report no
        signal here”), or with their complaint. Assets inside a gap need a non-phone reporting route (SMS short code,
        volunteer visits).
      </PageHeader>
      <div className="grid gap-5 lg:grid-cols-[1fr_320px]">
        <div>
          <RegionMap region={region} zones={zones} points={points} height="560px" />
          <div className="mt-2 flex flex-wrap gap-4 text-xs text-[var(--ink-soft)]">
            <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-red-600" />No signal (blind spot)</span>
            <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-amber-500" />Mixed reports</span>
            <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-green-600" />Signal OK</span>
            <span>Each circle is one 50 m square (locations are coarsened for privacy).</span>
          </div>
        </div>
        <aside className="space-y-4">
          <div className="ct-card grid grid-cols-2 gap-3 p-4 text-center">
            <div><div className="text-2xl font-semibold">{blind.length}</div><div className="text-xs text-[var(--ink-soft)]">Blind spots</div></div>
            <div><div className="text-2xl font-semibold">{feats.length}</div><div className="text-xs text-[var(--ink-soft)]">Signal reports</div></div>
          </div>
          <div className="ct-card p-0">
            <h2 className="border-b border-[var(--rule)] px-4 py-3 text-sm font-semibold">Assets within {NEAR_M} m of a blind spot</h2>
            {atRisk.length === 0 ? (
              <p className="p-4 text-sm text-[var(--ink-soft)]">{feats.length ? "None." : "No signal reports yet."}</p>
            ) : (
              <ul>{atRisk.map((a) => <li key={a.id} className="border-b border-[var(--rule)] px-4 py-2.5 text-sm">{a.name}</li>)}</ul>
            )}
          </div>
          {blind.length > 0 && (
            <div className="ct-card p-0">
              <h2 className="border-b border-[var(--rule)] px-4 py-3 text-sm font-semibold">Blind spots</h2>
              <ul className="max-h-64 overflow-y-auto">
                {blind.map((b) => (
                  <li key={b.id} className="border-b border-[var(--rule)] px-4 py-2 text-xs">
                    {b.lat.toFixed(5)}, {b.lon.toFixed(5)} · {b.bad} no-signal report{b.bad === 1 ? "" : "s"} · {when(b.last)}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </aside>
      </div>
    </main>
  );
}
