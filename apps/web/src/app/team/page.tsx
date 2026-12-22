"use client";

import { useState, type FormEvent } from "react";
import { PageHeader } from "@/components/StatusPill";
import { api, type Technician } from "@/lib/api";
import { useApi, useRegion } from "@/lib/hooks";
import { ASSET_CLASSES } from "@/lib/labels";

export default function TeamPage() {
  const region = useRegion();
  const techs = useApi<Technician[]>("/v1/technicians", 15000);
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ name: "", username: "", password: "", capacity: 4, skills: [] as string[] });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [created, setCreated] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!region) return;
    setBusy(true);
    setErr(null);
    try {
      const u = await api<{ id: string }>("/v1/users", {
        method: "POST",
        json: {
          username: f.username.trim(), password: f.password, role: "technician", full_name: f.name.trim(),
          district_id: region.district.id, block_id: region.block.id, panchayat_id: region.id, home: region.center,
        },
      });
      await api("/v1/technicians", {
        method: "POST",
        json: {
          name: f.name.trim(), home: region.center, skills: f.skills, capacity: f.capacity,
          block_id: region.block.id, user_id: u.id,
        },
      });
      setCreated(`${f.name} can now sign in as “${f.username}”.`);
      setF({ name: "", username: "", password: "", capacity: 4, skills: [] });
      setOpen(false);
      techs.reload();
    } catch (x) {
      setErr((x as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const list = techs.data ?? [];
  return (
    <main className="mx-auto max-w-5xl px-4 py-6 sm:px-6">
      <PageHeader title="Team" actions={!open && <button type="button" className="ct-btn" onClick={() => setOpen(true)}>+ Add technician</button>}>
        The people you can assign complaints to. Each technician gets their own login, sees only their jobs, and must
        upload a geotagged photo before a job can be marked fixed.
      </PageHeader>

      {created && <p className="mb-4 rounded-md bg-green-50 px-3 py-2 text-sm text-green-900">{created}</p>}

      {open && (
        <form onSubmit={submit} className="ct-card mb-6 grid gap-3 p-4 sm:grid-cols-2">
          <h2 className="font-semibold sm:col-span-2">New technician</h2>
          <label className="text-sm font-medium">Full name
            <input className="ct-input mt-1" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required minLength={2} />
          </label>
          <label className="text-sm font-medium">Login username
            <input className="ct-input mt-1" value={f.username} pattern="[a-zA-Z0-9._-]{3,40}" title="3-40 letters, digits, . _ -"
              onChange={(e) => setF({ ...f, username: e.target.value })} required />
          </label>
          <label className="text-sm font-medium">Password (min 8 characters)
            <input className="ct-input mt-1" type="text" value={f.password} minLength={8}
              onChange={(e) => setF({ ...f, password: e.target.value })} required />
          </label>
          <label className="text-sm font-medium">Max open jobs
            <input className="ct-input mt-1" type="number" min={1} max={50} value={f.capacity}
              onChange={(e) => setF({ ...f, capacity: Number(e.target.value) })} />
          </label>
          <fieldset className="sm:col-span-2">
            <legend className="text-sm font-medium">Can repair (leave empty for everything)</legend>
            <div className="mt-1 flex flex-wrap gap-3">
              {Object.entries(ASSET_CLASSES).map(([k, v]) => (
                <label key={k} className="flex items-center gap-1.5 text-sm">
                  <input type="checkbox" checked={f.skills.includes(k)} onChange={(e) =>
                    setF({ ...f, skills: e.target.checked ? [...f.skills, k] : f.skills.filter((s) => s !== k) })} />
                  {v}
                </label>
              ))}
            </div>
          </fieldset>
          {err && <p className="text-sm text-red-700 sm:col-span-2">{err}</p>}
          <div className="flex gap-2 sm:col-span-2">
            <button className="ct-btn" disabled={busy}>{busy ? "Saving…" : "Create technician"}</button>
            <button type="button" className="ct-btn-ghost" onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </form>
      )}

      {list.length === 0 ? (
        <div className="ct-empty">No technicians yet. Add the people who repair assets in {region?.name ?? "the region"}.</div>
      ) : (
        <div className="ct-card overflow-x-auto p-0">
          <table className="ct-table">
            <thead><tr><th>Name</th><th>Repairs</th><th>Open jobs</th><th>Status</th></tr></thead>
            <tbody>
              {list.map((t) => (
                <tr key={t.id}>
                  <td className="font-medium">{t.name}</td>
                  <td>{t.skills.length ? t.skills.map((s) => ASSET_CLASSES[s] ?? s).join(", ") : "Everything"}</td>
                  <td className="tabular-nums">{t.open_jobs} / {t.capacity}</td>
                  <td>{t.active ? "Active" : "Inactive"}{t.user_id ? "" : " · no login"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
