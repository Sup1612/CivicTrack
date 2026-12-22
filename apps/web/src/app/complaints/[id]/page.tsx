"use client";

import Link from "next/link";
import { use, useMemo, useState } from "react";
import { ProofPhoto } from "@/components/ProofPhoto";
import { COLORS, RegionMap, type MapPoint } from "@/components/RegionMap";
import { StatusPill } from "@/components/StatusPill";
import { api, type Asset, type GeoPoint, type Technician, type Ticket, type TicketEvent } from "@/lib/api";
import { useApi, useRegion } from "@/lib/hooks";
import { ASSET_CLASSES, FAULTS, STATE_LABEL, shortId, when } from "@/lib/labels";

const ASSIGNABLE = ["TRIAGED", "ASSIGNED", "REOPENED"];

function metres(a: GeoPoint, b: GeoPoint): number {
  const R = 6371000, toR = Math.PI / 180;
  const dLat = (b.lat - a.lat) * toR, dLon = (b.lon - a.lon) * toR;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * toR) * Math.cos(b.lat * toR) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

/** Actors are "<role>:<subject>" (subject = user id for staff). */
function actorLabel(actor: string, techsByUser: Map<string, string>): string {
  const [role, sub = ""] = actor.split(":");
  if (role === "system") return "System";
  if (role === "citizen" || role === "water_mitra") return "Citizen";
  if (role === "technician") return techsByUser.get(sub) ?? "Technician";
  return role.replace("_", " ").replace(/^./, (c) => c.toUpperCase());
}

export default function ComplaintPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const region = useRegion();
  const ticket = useApi<Ticket>(`/v1/tickets/${id}`, 6000);
  const events = useApi<TicketEvent[]>(`/v1/tickets/${id}/events`, 6000);
  const asset = useApi<Asset>(ticket.data ? `/v1/assets/${ticket.data.asset_id}` : null);
  const techs = useApi<Technician[]>("/v1/technicians");
  const verification = useApi<{ latest_p_good?: number | null; n_effective_votes?: number | null }>(
    ticket.data && ["VERIFYING", "VERIFIED_CLOSED", "REOPENED", "UNVERIFIED_CLOSED"].includes(ticket.data.state)
      ? `/v1/verification/${id}` : null, 8000);
  const [tech, setTech] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const t = ticket.data;
  const a = asset.data;
  const techName = new Map((techs.data ?? []).map((x) => [x.id, x.name]));
  const techUser = new Map((techs.data ?? []).filter((x) => x.user_id).map((x) => [x.user_id!, x.name]));
  const claim = [...(events.data ?? [])].reverse().find((e) => e.to_state === "CLAIMED_FIXED");
  const proofGeom = claim?.payload?.geom as GeoPoint | undefined;
  const proofMedia = (claim?.payload?.media_ids as string[] | undefined) ?? [];

  const points: MapPoint[] = useMemo(() => {
    const p: MapPoint[] = [];
    if (a) p.push({ id: "asset", lon: a.geom.lon, lat: a.geom.lat, color: COLORS.asset, title: a.name, subtitle: "Asset" });
    if (proofGeom) p.push({ id: "proof", lon: proofGeom.lon, lat: proofGeom.lat, color: COLORS.verifying, title: "Proof photo location" });
    return p;
  }, [a, proofGeom]);

  async function assign() {
    if (!tech) return;
    setBusy(true);
    setErr(null);
    try {
      await api(`/v1/tickets/${id}/assign`, { method: "POST", json: { technician_id: tech, reason: "assigned from Service Desk" } });
      ticket.reload();
      events.reload();
      techs.reload();
    } catch (x) {
      setErr((x as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (ticket.error) return <main className="p-8 text-sm text-red-700">{ticket.error}</main>;
  if (!t || !region) return <main className="p-8 text-sm text-[var(--ink-soft)]">Loading…</main>;
  return (
    <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6">
      <Link href="/complaints" className="text-sm no-underline">← Complaints</Link>
      <header className="mb-5 mt-3 flex flex-wrap items-start justify-between gap-3 border-b border-[var(--rule)] pb-4">
        <div>
          <p className="font-mono text-xs text-[var(--ink-soft)]">Complaint #{shortId(t.id)}</p>
          <h1 className="text-[1.5rem] font-semibold tracking-tight">{a?.name ?? "…"}</h1>
          <p className="text-sm text-[var(--ink-soft)]">
            {FAULTS[t.fault_code ?? ""] ?? "Reported problem"} · {a ? ASSET_CLASSES[a.asset_class] : ""} · reported {when(t.opened_at)}
          </p>
        </div>
        <StatusPill state={t.state} />
      </header>

      <div className="grid gap-5 lg:grid-cols-[1fr_360px]">
        <div className="space-y-5">
          {a && <RegionMap region={region} points={points} height="320px" />}
          {proofGeom && a && (
            <p className="text-xs text-[var(--ink-soft)]">
              Proof photo taken {Math.round(metres(a.geom, proofGeom))} m from the asset
              {typeof claim?.payload?.gps_accuracy_m === "number" ? ` (GPS ±${Math.round(claim.payload.gps_accuracy_m as number)} m)` : ""}.
            </p>
          )}

          <section className="ct-card p-4">
            <h2 className="mb-3 text-sm font-semibold">History</h2>
            <ol className="space-y-3">
              {(events.data ?? []).map((e) => (
                <li key={e.seq} className="flex gap-3 text-sm">
                  <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-[#0f3d5c]" />
                  <div>
                    <div className="font-medium">
                      {e.to_state ? STATE_LABEL[e.to_state] ?? e.to_state : e.kind}
                      <span className="font-normal text-[var(--ink-soft)]"> · {actorLabel(e.actor, techUser)} · {when(e.at)}</span>
                    </div>
                    {e.reason && <div className="text-xs text-[var(--ink-soft)]">{e.reason}</div>}
                    {e.to_state === "ASSIGNED" && typeof e.payload?.technician_id === "string" && (
                      <div className="text-xs text-[var(--ink-soft)]">To {techName.get(e.payload.technician_id) ?? "technician"}</div>
                    )}
                    {typeof e.payload?.notes === "string" && e.payload.notes && (
                      <div className="text-xs text-[var(--ink-soft)]">“{e.payload.notes}”</div>
                    )}
                  </div>
                </li>
              ))}
            </ol>
          </section>
        </div>

        <aside className="space-y-4">
          <section className="ct-card space-y-3 p-4">
            <h2 className="text-sm font-semibold">Technician</h2>
            <p className="text-sm">
              {t.assigned_technician_id ? techName.get(t.assigned_technician_id) ?? "Assigned" : "Not assigned yet"}
            </p>
            {ASSIGNABLE.includes(t.state) ? (
              (techs.data ?? []).length === 0 ? (
                <p className="text-sm text-[var(--ink-soft)]">Add a technician on the <Link href="/team">Team</Link> page first.</p>
              ) : (
                <>
                  <select className="ct-input" value={tech} onChange={(e) => setTech(e.target.value)}>
                    <option value="">Choose a technician…</option>
                    {(techs.data ?? []).filter((x) => x.active && x.id !== t.assigned_technician_id).map((x) => (
                      <option key={x.id} value={x.id}>{x.name} ({x.open_jobs}/{x.capacity} jobs)</option>
                    ))}
                  </select>
                  <button type="button" className="ct-btn w-full" disabled={!tech || busy} onClick={assign}>
                    {t.assigned_technician_id ? "Reassign" : "Assign"}
                  </button>
                </>
              )
            ) : t.state === "REPORTED" ? (
              <p className="text-xs text-[var(--ink-soft)]">Being triaged automatically; assignment opens in a moment.</p>
            ) : null}
            {err && <p className="text-sm text-red-700">{err}</p>}
          </section>

          <section className="ct-card space-y-3 p-4">
            <h2 className="text-sm font-semibold">Proof of repair</h2>
            {proofMedia.length ? (
              proofMedia.map((m) => <ProofPhoto key={m} mediaId={m} />)
            ) : (
              <p className="text-sm text-[var(--ink-soft)]">
                The assigned technician must upload a geotagged photo from <em>My jobs</em> before this can be marked fixed.
              </p>
            )}
          </section>

          {["VERIFYING", "VERIFIED_CLOSED", "REOPENED", "UNVERIFIED_CLOSED"].includes(t.state) && (
            <section className="ct-card space-y-2 p-4 text-sm">
              <h2 className="font-semibold">Citizen confirmation</h2>
              <p className="text-[var(--ink-soft)]">
                After a fix, people who scan the QR code are asked “Is it working now?”. The complaint closes once enough
                independent people confirm, and reopens if they say it is still broken.
              </p>
              {typeof verification.data?.latest_p_good === "number" && (
                <p>
                  Confidence it works: <strong>{Math.round(verification.data.latest_p_good * 100)}%</strong>
                  {typeof verification.data.n_effective_votes === "number" &&
                    ` from ${verification.data.n_effective_votes.toFixed(1)} independent confirmations`}
                </p>
              )}
            </section>
          )}
        </aside>
      </div>
    </main>
  );
}
