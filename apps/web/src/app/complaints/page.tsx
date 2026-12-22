"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { PageHeader, StatusPill } from "@/components/StatusPill";
import type { Asset, Technician, Ticket } from "@/lib/api";
import { useApi, useRegion } from "@/lib/hooks";
import { FAULTS, shortId, when } from "@/lib/labels";

const FILTERS: Record<string, { label: string; states: string[] | null }> = {
  open: { label: "Open", states: ["REPORTED", "TRIAGED", "ASSIGNED", "IN_REPAIR", "CLAIMED_FIXED", "VERIFYING", "REOPENED"] },
  unassigned: { label: "Awaiting assignment", states: ["REPORTED", "TRIAGED", "REOPENED"] },
  repair: { label: "In repair", states: ["ASSIGNED", "IN_REPAIR"] },
  verifying: { label: "Awaiting confirmation", states: ["CLAIMED_FIXED", "VERIFYING"] },
  closed: { label: "Resolved", states: ["VERIFIED_CLOSED", "UNVERIFIED_CLOSED"] },
  all: { label: "All", states: null },
};

function ComplaintsInner() {
  const region = useRegion();
  const router = useRouter();
  const q = useSearchParams();
  const filter = FILTERS[q.get("filter") ?? "open"] ? (q.get("filter") ?? "open") : "open";
  const tickets = useApi<{ items: Ticket[] }>("/v1/tickets?limit=1000", 8000);
  const assets = useApi<{ items: Asset[] }>(region ? `/v1/assets?panchayat_id=${region.id}&limit=1000` : null);
  const techs = useApi<Technician[]>("/v1/technicians");
  const aName = new Map((assets.data?.items ?? []).map((a) => [a.id, a.name]));
  const tName = new Map((techs.data ?? []).map((t) => [t.id, t.name]));
  const states = FILTERS[filter].states;
  const rows = (tickets.data?.items ?? []).filter((t) => !states || states.includes(t.state));

  return (
    <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6">
      <PageHeader title="Complaints">
        Complaints arrive from the citizen app when someone scans an asset&apos;s QR code. Open one to assign a technician.
      </PageHeader>
      <div className="mb-4 flex flex-wrap gap-1.5">
        {Object.entries(FILTERS).map(([k, v]) => (
          <button key={k} type="button" onClick={() => router.replace(`/complaints?filter=${k}`)}
            className={`rounded-full border px-3 py-1 text-xs font-semibold ${k === filter ? "border-[#0f3d5c] bg-[#0f3d5c] text-white" : "border-[var(--rule)] bg-white text-[var(--ink-soft)]"}`}>
            {v.label}
          </button>
        ))}
      </div>
      {tickets.error && <p className="mb-3 text-sm text-red-700">{tickets.error}</p>}
      {rows.length === 0 ? (
        <div className="ct-empty">No complaints in this view.</div>
      ) : (
        <div className="ct-card overflow-x-auto p-0">
          <table className="ct-table">
            <thead><tr><th>#</th><th>Asset</th><th>Problem</th><th>Status</th><th>Technician</th><th>Reported</th></tr></thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.id} className="cursor-pointer" onClick={() => router.push(`/complaints/${t.id}`)}>
                  <td className="font-mono text-xs"><Link href={`/complaints/${t.id}`}>{shortId(t.id)}</Link></td>
                  <td className="font-medium">{aName.get(t.asset_id) ?? "—"}</td>
                  <td>{FAULTS[t.fault_code ?? ""] ?? "—"}</td>
                  <td><StatusPill state={t.state} /></td>
                  <td>{t.assigned_technician_id ? tName.get(t.assigned_technician_id) ?? "—" : <span className="text-[var(--ink-soft)]">Unassigned</span>}</td>
                  <td className="whitespace-nowrap text-[var(--ink-soft)]">{when(t.opened_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}

export default function ComplaintsPage() {
  return <Suspense><ComplaintsInner /></Suspense>;
}
