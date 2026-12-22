"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState, type FormEvent } from "react";
import { QrCard } from "@/components/QrCard";
import { COLORS, RegionMap, type MapPoint } from "@/components/RegionMap";
import { PageHeader } from "@/components/StatusPill";
import { api, type Asset } from "@/lib/api";
import { useApi, useRegion } from "@/lib/hooks";
import { ASSET_CLASSES } from "@/lib/labels";

function inside(poly: number[][], lon: number, lat: number): boolean {
  let c = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if (yi > lat !== yj > lat && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
}

function AssetsInner() {
  const region = useRegion();
  const q = useSearchParams();
  const assets = useApi<{ items: Asset[] }>(region ? `/v1/assets?panchayat_id=${region.id}&limit=1000` : null);
  const [selected, setSelected] = useState<string | null>(q.get("focus"));
  const [adding, setAdding] = useState(q.get("add") === "1");
  const [pin, setPin] = useState<{ lon: number; lat: number } | null>(null);
  const [name, setName] = useState("");
  const [cls, setCls] = useState("water_atm");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const items = useMemo(() => assets.data?.items ?? [], [assets.data]);
  const sel = items.find((a) => a.id === selected) ?? null;
  useEffect(() => { if (adding) setSelected(null); }, [adding]);

  const points: MapPoint[] = useMemo(() => items.map((a) => ({
    id: a.id, lon: a.geom.lon, lat: a.geom.lat, color: a.id === selected ? COLORS.verifying : COLORS.asset,
    emphasis: a.id === selected, title: a.name, subtitle: ASSET_CLASSES[a.asset_class],
  })), [items, selected]);

  async function create(e: FormEvent) {
    e.preventDefault();
    if (!region || !pin) return;
    setBusy(true);
    setErr(null);
    try {
      const a = await api<Asset>("/v1/assets", {
        method: "POST",
        json: { name: name.trim(), asset_class: cls, panchayat_id: region.id, geom: pin, source_type: "manual" },
      });
      setAdding(false);
      setPin(null);
      setName("");
      assets.reload();
      setSelected(a.id);
    } catch (x) {
      setErr((x as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!region) return <main className="p-8 text-sm">Loading…</main>;
  const outside = pin && !inside(region.boundary.coordinates[0], pin.lon, pin.lat);
  return (
    <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
      <PageHeader title="Assets & QR codes"
        actions={!adding && <button type="button" className="ct-btn" onClick={() => setAdding(true)}>+ Add asset</button>}>
        Register each water point, pump, light or toilet at its real location, then print its QR code and stick it on
        the asset. Citizens scan it to file a complaint.
      </PageHeader>

      <div className="grid gap-5 lg:grid-cols-[1fr_380px]">
        <div>
          {adding && (
            <p className="mb-2 rounded-md bg-blue-50 px-3 py-2 text-sm text-blue-900">
              Click the map where the asset stands (switch to <em>Satellite</em> to see the buildings). You can drag the pin.
            </p>
          )}
          <RegionMap region={region} points={points} pin={adding ? pin : null} crosshair={adding}
            onMapClick={(p) => adding && setPin(p)} onPointClick={adding ? undefined : setSelected} height="520px" />
        </div>

        <aside className="space-y-4">
          {adding && (
            <form onSubmit={create} className="ct-card space-y-3 p-4">
              <h2 className="font-semibold">New asset</h2>
              <label className="block text-sm font-medium">Name
                <input className="ct-input mt-1" value={name} onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Water ATM near bus stop" required minLength={3} maxLength={120} />
              </label>
              <label className="block text-sm font-medium">Type
                <select className="ct-input mt-1" value={cls} onChange={(e) => setCls(e.target.value)}>
                  {Object.entries(ASSET_CLASSES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </label>
              <p className="text-sm text-[var(--ink-soft)]">
                Location: {pin ? `${pin.lat.toFixed(6)}, ${pin.lon.toFixed(6)}` : "click the map"}
              </p>
              {outside && <p className="text-sm text-amber-700">This point is outside the region boundary.</p>}
              {err && <p className="text-sm text-red-700">{err}</p>}
              <div className="flex gap-2">
                <button className="ct-btn" disabled={!pin || busy}>{busy ? "Saving…" : "Save asset"}</button>
                <button type="button" className="ct-btn-ghost" onClick={() => { setAdding(false); setPin(null); }}>Cancel</button>
              </div>
            </form>
          )}

          {sel && !adding && (
            <div className="ct-card space-y-3 p-4">
              <div>
                <h2 className="font-semibold">{sel.name}</h2>
                <p className="text-xs text-[var(--ink-soft)]">
                  {ASSET_CLASSES[sel.asset_class]} · {sel.geom.lat.toFixed(6)}, {sel.geom.lon.toFixed(6)}
                </p>
              </div>
              <QrCard asset={sel} />
            </div>
          )}

          <div className="ct-card p-0">
            <h2 className="border-b border-[var(--rule)] px-4 py-3 text-sm font-semibold">{items.length} assets</h2>
            {items.length === 0 && <p className="p-4 text-sm text-[var(--ink-soft)]">No assets yet. Use “Add asset”.</p>}
            <ul className="max-h-80 overflow-y-auto">
              {items.map((a) => (
                <li key={a.id}>
                  <button type="button" onClick={() => { setAdding(false); setSelected(a.id); }}
                    className={`block w-full border-b border-[var(--rule)] px-4 py-2.5 text-left text-sm hover:bg-slate-50 ${a.id === selected ? "bg-slate-100" : ""}`}>
                    <span className="font-medium">{a.name}</span>
                    <span className="block text-xs text-[var(--ink-soft)]">{ASSET_CLASSES[a.asset_class]}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </aside>
      </div>
    </main>
  );
}

export default function AssetsPage() {
  return <Suspense><AssetsInner /></Suspense>;
}
