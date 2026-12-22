"use client";

import { useState } from "react";
import exifr from "exifr";
import { PageHeader, StatusPill } from "@/components/StatusPill";
import { api, uuid, type Asset, type GeoPoint, type Ticket } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { ASSET_CLASSES, FAULTS, shortId, when } from "@/lib/labels";

interface Me { technician_id?: string | null; full_name?: string | null }
type Geo = GeoPoint & { accuracy?: number; source: "photo" | "device" };

function metres(a: GeoPoint, b: GeoPoint): number {
  const R = 6371000, r = Math.PI / 180;
  const h = Math.sin(((b.lat - a.lat) * r) / 2) ** 2 +
    Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(((b.lon - a.lon) * r) / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function ProofForm({ ticket, asset, onDone }: { ticket: Ticket; asset: Asset | undefined; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [geo, setGeo] = useState<Geo | null>(null);
  const [notes, setNotes] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function pick(f: File | null) {
    setErr(null);
    setGeo(null);
    setFile(f);
    setPreview(f ? URL.createObjectURL(f) : null);
    if (!f) return;
    if (!/^image\/(jpeg|png|webp)$/.test(f.type)) {
      setErr("Use a JPEG, PNG or WebP photo (on iPhone: Settings → Camera → Formats → Most Compatible).");
      return;
    }
    try {
      const g = await exifr.gps(f);
      if (g && Number.isFinite(g.latitude) && Number.isFinite(g.longitude)) {
        setGeo({ lat: g.latitude, lon: g.longitude, source: "photo" });
        return;
      }
    } catch { /* no EXIF */ }
    setMsg("This photo has no GPS tag. Use your device location instead (be at the asset).");
  }

  function deviceLocation() {
    setErr(null);
    if (!navigator.geolocation) { setErr("This browser cannot read the location."); return; }
    navigator.geolocation.getCurrentPosition(
      (p) => { setGeo({ lat: p.coords.latitude, lon: p.coords.longitude, accuracy: p.coords.accuracy, source: "device" }); setMsg(null); },
      (e) => setErr(`Location unavailable: ${e.message}`),
      { enableHighAccuracy: true, timeout: 20000 },
    );
  }

  async function submit() {
    if (!file || !geo) return;
    setBusy(true);
    setErr(null);
    try {
      setMsg("Uploading photo…");
      const up = await api<{ media_id: string; direct_upload: string }>("/v1/media/uploads", {
        method: "POST", json: { content_type: file.type },
      });
      await api(up.direct_upload, { method: "PUT", body: file, headers: { "Content-Type": file.type } });
      await api(`/v1/media/${up.media_id}/complete`, { method: "POST" });
      setMsg("Processing photo (stripping metadata, blurring faces)…");
      for (let i = 0; i < 40; i++) {
        const m = await api<{ status: string }>(`/v1/media/${up.media_id}`);
        if (m.status === "ready") break;
        if (m.status === "rejected") throw new Error("The photo was rejected. Try another picture.");
        await sleep(1500);
      }
      setMsg("Submitting proof…");
      await api(`/v1/tickets/${ticket.id}/claim-fixed`, {
        method: "POST",
        json: {
          client_event_id: `proof-${uuid()}`, t: new Date().toISOString(), media_ids: [up.media_id],
          geom: { lon: geo.lon, lat: geo.lat }, gps_accuracy_m: geo.accuracy ?? null, notes: notes || null,
        },
      });
      setMsg(null);
      onDone();
    } catch (x) {
      setErr((x as Error).message);
      setMsg(null);
    } finally {
      setBusy(false);
    }
  }

  const dist = geo && asset ? metres(asset.geom, geo) : null;
  return (
    <div className="mt-3 space-y-3 rounded-lg border border-[var(--rule)] bg-slate-50 p-3">
      <p className="text-sm font-medium">Proof of repair (required)</p>
      <input type="file" accept="image/jpeg,image/png,image/webp" capture="environment"
        onChange={(e) => pick(e.target.files?.[0] ?? null)} className="block text-sm" />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {preview && <img src={preview} alt="" className="max-h-48 rounded-md border border-[var(--rule)]" />}
      {file && (
        <div className="text-sm">
          {geo ? (
            <p className={dist !== null && dist > 300 ? "text-amber-700" : "text-green-800"}>
              Location {geo.lat.toFixed(6)}, {geo.lon.toFixed(6)} (from {geo.source === "photo" ? "photo GPS tag" : "this device"}
              {geo.accuracy ? `, ±${Math.round(geo.accuracy)} m` : ""})
              {dist !== null && ` · ${Math.round(dist)} m from the asset`}
              {dist !== null && dist > 300 && ". That is far from the asset; reviewers will see this."}
            </p>
          ) : (
            <button type="button" className="ct-btn-ghost" onClick={deviceLocation}>Use my current location</button>
          )}
        </div>
      )}
      <textarea className="ct-input" rows={2} placeholder="What was fixed? (optional)" value={notes} onChange={(e) => setNotes(e.target.value)} />
      {msg && <p className="text-sm text-[var(--ink-soft)]">{msg}</p>}
      {err && <p className="text-sm text-red-700">{err}</p>}
      <button type="button" className="ct-btn" disabled={!file || !geo || busy} onClick={submit}>Mark as fixed</button>
    </div>
  );
}

export default function JobsPage() {
  const me = useApi<Me>("/v1/me");
  const techId = me.data?.technician_id;
  const jobs = useApi<{ items: Ticket[] }>(techId ? `/v1/tickets?assigned_technician_id=${techId}&limit=200` : null, 10000);
  const assets = useApi<{ items: Asset[] }>("/v1/assets?limit=1000");
  const [openId, setOpenId] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const byId = new Map((assets.data?.items ?? []).map((a) => [a.id, a]));
  const mine = jobs.data?.items ?? [];
  const active = mine.filter((t) => ["ASSIGNED", "IN_REPAIR"].includes(t.state));
  const done = mine.filter((t) => !["ASSIGNED", "IN_REPAIR"].includes(t.state));

  async function accept(id: string) {
    setErr(null);
    try {
      await api(`/v1/tickets/${id}/accept`, { method: "POST" });
      jobs.reload();
      setOpenId(id);
    } catch (x) {
      setErr((x as Error).message);
    }
  }

  if (me.data && !techId)
    return <main className="p-8 text-sm">This login is not linked to a technician. Ask the administrator to add you on the Team page.</main>;
  return (
    <main className="mx-auto max-w-3xl px-4 py-6 sm:px-6">
      <PageHeader title="My jobs">
        Accept a job when you start, then upload a photo of the repaired asset taken on site. A job cannot be marked
        fixed without a geotagged photo.
      </PageHeader>
      {err && <p className="mb-3 text-sm text-red-700">{err}</p>}
      {active.length === 0 && <div className="ct-empty">No open jobs assigned to you.</div>}
      <ul className="space-y-3">
        {active.map((t) => {
          const a = byId.get(t.asset_id);
          return (
            <li key={t.id} className="ct-card p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="font-semibold">{a?.name ?? "Asset"}</p>
                  <p className="text-xs text-[var(--ink-soft)]">
                    #{shortId(t.id)} · {FAULTS[t.fault_code ?? ""] ?? "Problem"} · {a ? ASSET_CLASSES[a.asset_class] : ""} · {when(t.opened_at)}
                  </p>
                  {a && (
                    <a className="text-xs" target="_blank" rel="noreferrer"
                      href={`https://www.google.com/maps/dir/?api=1&destination=${a.geom.lat},${a.geom.lon}`}>Directions →</a>
                  )}
                </div>
                <StatusPill state={t.state} />
              </div>
              {t.state === "ASSIGNED" && (
                <button type="button" className="ct-btn mt-3" onClick={() => accept(t.id)}>Accept & start repair</button>
              )}
              {t.state === "IN_REPAIR" && (openId === t.id ? (
                <ProofForm ticket={t} asset={a} onDone={() => { setOpenId(null); jobs.reload(); }} />
              ) : (
                <button type="button" className="ct-btn mt-3" onClick={() => setOpenId(t.id)}>Upload proof & mark fixed</button>
              ))}
            </li>
          );
        })}
      </ul>
      {done.length > 0 && (
        <>
          <h2 className="mb-2 mt-8 text-sm font-semibold text-[var(--ink-soft)]">Submitted</h2>
          <ul className="space-y-2">
            {done.map((t) => (
              <li key={t.id} className="flex items-center justify-between rounded-md border border-[var(--rule)] bg-white px-3 py-2 text-sm">
                <span>{byId.get(t.asset_id)?.name ?? "Asset"} <span className="text-xs text-[var(--ink-soft)]">#{shortId(t.id)}</span></span>
                <StatusPill state={t.state} />
              </li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
}
