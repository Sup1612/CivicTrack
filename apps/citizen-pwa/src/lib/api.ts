// Citizen identity is a pseudonymous device key (no phone number, no login). All calls are same-origin /v1/*.
const KEY = "ct-device-key";
const TOKEN = "ct-device-token";

function deviceKey(): string {
  let k = localStorage.getItem(KEY);
  if (!k) {
    const b = new Uint8Array(32);
    crypto.getRandomValues(b);
    k = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
    localStorage.setItem(KEY, k);
  }
  return k;
}

async function signIn(): Promise<string> {
  const r = await fetch("/v1/auth/device", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ device_key: deviceKey(), preferred_lang: localStorage.getItem("ct-lang") ?? "en" }),
  });
  if (!r.ok) throw new Error(`sign-in failed (${r.status})`);
  const t = ((await r.json()) as { access_token: string }).access_token;
  localStorage.setItem(TOKEN, t);
  return t;
}

export async function authHeader(): Promise<Record<string, string>> {
  const t = localStorage.getItem(TOKEN) ?? (await signIn());
  return { Authorization: `Bearer ${t}` };
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function call<T>(path: string, init: { method?: string; json?: unknown; auth?: boolean } = {}):
    Promise<{ data: T; headers: Headers }> {
  const go = async () => {
    const headers: Record<string, string> = init.auth === false ? {} : await authHeader();
    if (init.json !== undefined) headers["Content-Type"] = "application/json";
    return fetch(path, { method: init.method ?? "GET", headers,
      body: init.json === undefined ? undefined : JSON.stringify(init.json) });
  };
  let r = await go();
  if (r.status === 401 && init.auth !== false) {
    localStorage.removeItem(TOKEN);
    r = await go();
  }
  if (!r.ok) {
    let msg = `${r.status}`;
    try {
      const b = (await r.json()) as { detail?: unknown };
      msg = typeof b.detail === "string" ? b.detail
        : Array.isArray(b.detail) ? b.detail.map((d: { msg?: string; loc?: unknown[] }) =>
            `${(d.loc ?? []).slice(1).join(".")}: ${d.msg ?? ""}`).join("; ")
        : JSON.stringify(b.detail);
    } catch { /* not json */ }
    throw new ApiError(r.status, msg);
  }
  const data = (r.status === 204 ? undefined : await r.json()) as T;
  return { data, headers: r.headers };
}

export interface QrAsset {
  asset_id: string; short_code: string; name: string; asset_class: string; panchayat_id: string;
  open_ticket_id: string | null; open_ticket_state: string | null;
}

export const resolveToken = (token: string) =>
  call<QrAsset>(`/v1/qr/resolve/${encodeURIComponent(token)}`, { auth: false }).then((r) => r.data);
export const resolveCode = (code: string) =>
  call<QrAsset>(`/v1/qr/code/${encodeURIComponent(code)}`, { auth: false }).then((r) => r.data);

/** One consent per purpose per device, created when the person ticks the box. */
export async function consentFor(purpose: "signal_sample" | "photo"): Promise<string> {
  const k = `ct-consent-${purpose}`;
  const have = localStorage.getItem(k);
  if (have) return have;
  const { data } = await call<{ id: string }>("/v1/consents", { method: "POST", json: { purpose, text_version: "v1" } });
  localStorage.setItem(k, data.id);
  return data.id;
}

export function uuid(): string {
  return crypto.randomUUID();
}

export interface Fix { lon: number; lat: number; accuracy: number }

export function locate(timeoutMs = 15000): Promise<Fix | null> {
  return new Promise((resolve) => {
    if (!navigator.geolocation) return resolve(null);
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lon: p.coords.longitude, lat: p.coords.latitude, accuracy: p.coords.accuracy }),
      () => resolve(null),
      { enableHighAccuracy: true, timeout: timeoutMs, maximumAge: 60000 },
    );
  });
}
