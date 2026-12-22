"use client";
// Thin client for the CivicTrack API. All calls go to /v1/* on this origin (proxied by next.config.ts).

export type Role =
  | "citizen" | "water_mitra" | "technician" | "dispatcher" | "panchayat_officer"
  | "district_officer" | "auditor" | "admin";

export interface Session { token: string; role: Role; username: string }

export interface GeoPoint { lon: number; lat: number }

export interface Asset {
  id: string; name: string; asset_class: string; panchayat_id: string; block_id?: string | null;
  geom: GeoPoint; install_date?: string | null;
}

export interface Ticket {
  id: string; asset_id: string; state: string; fault_code?: string | null; severity?: number | null;
  priority?: number | null; opened_at: string; sla_deadline?: string | null; escalation_level: number;
  assigned_technician_id?: string | null; p_good?: number | null; delay_cause?: string | null;
}

export interface TicketEvent {
  seq: number; at: string; kind: string; from_state?: string | null; to_state?: string | null;
  actor: string; reason?: string | null; payload: Record<string, unknown>;
}

export interface Technician {
  id: string; name: string; skills: string[]; capacity: number; open_jobs: number;
  home: GeoPoint; active: boolean; block_id?: string | null; user_id?: string | null;
}

export interface Region {
  id: string; name: string; name_local?: string;
  district: { id: string; name: string }; block: { id: string; name: string };
  center: GeoPoint; zoom: number; bbox: [number, number, number, number];
  boundary: { type: "Polygon"; coordinates: number[][][] }; boundary_note?: string;
}

const KEY = "ct-session";

export function getSession(): Session | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
}

export function setSession(s: Session | null): void {
  if (s) localStorage.setItem(KEY, JSON.stringify(s));
  else localStorage.removeItem(KEY);
  window.dispatchEvent(new Event("ct-session"));
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

function detail(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map((x) => (x as { msg?: string }).msg ?? JSON.stringify(x)).join("; ");
  }
  return fallback;
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const s = getSession();
  if (s) headers.set("Authorization", `Bearer ${s.token}`);
  let body = init.body;
  if (init.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  }
  const r = await fetch(path, { ...init, headers, body });
  if (r.status === 401 && s) setSession(null);
  if (!r.ok) {
    let parsed: unknown = null;
    try {
      parsed = await r.json();
    } catch { /* not json */ }
    throw new ApiError(r.status, detail(parsed, `${r.status} ${r.statusText}`));
  }
  if (r.status === 204) return undefined as T;
  const ct = r.headers.get("content-type") ?? "";
  return (ct.includes("json") ? await r.json() : await r.blob()) as T;
}

export async function login(username: string, password: string): Promise<Session> {
  const r = await api<{ access_token: string; role: Role }>("/v1/auth/login", {
    method: "POST", json: { username, password },
  });
  const s = { token: r.access_token, role: r.role, username };
  setSession(s);
  return s;
}

export function uuid(): string {
  return crypto.randomUUID();
}

export const isManager = (r?: Role) => r === "admin" || r === "dispatcher" || r === "district_officer";

/** The citizen app's address, as seen from this browser (QR codes point there). */
export function citizenAppUrl(): string {
  const env = process.env.NEXT_PUBLIC_CITIZEN_URL;
  if (env) return env.replace(/\/$/, "");
  return `${window.location.protocol}//${window.location.hostname}:5173`;
}
