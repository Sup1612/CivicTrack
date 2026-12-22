import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, call, consentFor, locate, resolveCode, resolveToken, uuid, type Fix, type QrAsset } from "./lib/api";
import { decodeFile, parse, scanCamera, type Scanned } from "./lib/qr";
import { enqueue, flush, pendingCount, startQueueWorker } from "./lib/queue";
import en from "./locales/en.json";
import hi from "./locales/hi.json";
import kn from "./locales/kn.json";

const CATALOGS = { en, kn, hi } as const;
type Lang = keyof typeof CATALOGS;

const FAULTS = [
  { code: "PUMP_FAILURE", emoji: "⚙️" },
  { code: "POWER_FAILURE", emoji: "⚡" },
  { code: "PAYMENT_MODULE", emoji: "💳" },
  { code: "FILTER_RO", emoji: "💧" },
  { code: "SOURCE_DRY", emoji: "🚫" },
  { code: "OTHER", emoji: "⋯" },
] as const;

const CLASS: Record<string, string> = { water_atm: "Water ATM", handpump: "Hand pump", streetlight: "Streetlight", toilet: "Public toilet" };
const IN_PROGRESS: Record<string, string> = {
  REPORTED: "Reported, waiting for a technician", TRIAGED: "Reported, waiting for a technician",
  ASSIGNED: "A technician has been assigned", IN_REPAIR: "A technician is repairing it",
  REOPENED: "Reopened, waiting for a technician",
};
const SIGNAL = [
  { v: 0, label: "No signal" },
  { v: 2, label: "Weak" },
  { v: 4, label: "Good" },
] as const;

type Screen =
  | { k: "home" }
  | { k: "scan" }
  | { k: "asset"; asset: QrAsset; reporting?: boolean }
  | { k: "done"; title: string; body: string; ticket?: string | null }
  | { k: "signal" };

const shortId = (id: string) => id.replace(/-/g, "").slice(0, 8).toUpperCase();

function loadLang(): Lang {
  const s = localStorage.getItem("ct-lang");
  return s === "kn" || s === "hi" ? s : "en";
}

function netType(): string | null {
  return (navigator as Navigator & { connection?: { effectiveType?: string } }).connection?.effectiveType ?? null;
}

export default function App() {
  const [lang, setLang] = useState<Lang>(loadLang);
  const [screen, setScreen] = useState<Screen>({ k: "home" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState(0);
  const [online, setOnline] = useState(navigator.onLine);
  const [code, setCode] = useState("");

  const t = useMemo(() => {
    const cat = CATALOGS[lang] as Record<string, string>;
    return (key: string, fallback?: string) => cat[key] ?? (en as Record<string, string>)[key] ?? fallback ?? key;
  }, [lang]);

  useEffect(() => {
    startQueueWorker();
    const refresh = () => void pendingCount().then(setPending);
    refresh();
    const on = () => { setOnline(true); void flush().then((r) => setPending(r.remaining)); };
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    const id = setInterval(refresh, 5000);
    return () => { window.removeEventListener("online", on); window.removeEventListener("offline", off); clearInterval(id); };
  }, []);

  const open = useCallback(async (s: Scanned) => {
    setErr(null);
    setBusy(true);
    try {
      const asset = "token" in s ? await resolveToken(s.token) : await resolveCode(s.code);
      setScreen({ k: "asset", asset });
      if ("token" in s) window.history.replaceState(null, "", `/r/${s.token}`);
    } catch (e) {
      setErr(e instanceof ApiError && e.status === 404 ? "This QR code is not registered with CivicTrack." :
        "Could not look up this code. Check your connection and try again.");
      setScreen({ k: "home" });
    } finally {
      setBusy(false);
    }
  }, []);

  // Opened from a scanned sticker: /r/<token>
  useEffect(() => {
    const m = window.location.pathname.match(/^\/r\/([A-Za-z0-9._~-]+)/);
    const c = new URLSearchParams(window.location.search).get("code");
    if (m) void open({ token: m[1] });
    else if (c) void open({ code: c.toUpperCase() });
  }, [open]);

  const home = () => {
    window.history.replaceState(null, "", "/");
    setErr(null);
    setScreen({ k: "home" });
  };

  async function upload(file: File | undefined) {
    if (!file) return;
    setErr(null);
    setBusy(true);
    try {
      const text = await decodeFile(file);
      const s = text ? parse(text) : null;
      if (!s) {
        setErr(text ? "That QR code is not a CivicTrack code." : "No QR code found in that picture. Try a sharper, closer image.");
        return;
      }
      await open(s);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app">
      <header className="top">
        <button type="button" className="brand" onClick={home}>
          <span className="logo">CT</span> CivicTrack
        </button>
        <div className="langs">
          {(["en", "kn", "hi"] as Lang[]).map((l) => (
            <button key={l} type="button" className={lang === l ? "on" : ""}
              onClick={() => { setLang(l); localStorage.setItem("ct-lang", l); }}>{l}</button>
          ))}
        </div>
      </header>

      {!online && <div className="banner">{t("offline.banner")}{pending ? ` · ${pending} waiting` : ""}</div>}
      {online && pending > 0 && <div className="banner">{pending} report(s) waiting to send…</div>}
      {err && <div className="error" role="alert">{err}</div>}

      {screen.k === "home" && (
        <main>
          <h1>Report a problem</h1>
          <p className="soft">Scan the QR sticker on the water ATM, hand pump, streetlight or toilet.</p>
          <button type="button" className="primary big" onClick={() => setScreen({ k: "scan" })} disabled={busy}>
            📷 Scan QR code
          </button>
          <label className="secondary big">
            🖼️ Upload QR image
            <input type="file" accept="image/*" hidden onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = ""; }} />
          </label>
          <form className="code" onSubmit={(e) => { e.preventDefault(); const s = parse(code); if (s) void open(s); else setErr("Enter the code printed under the QR."); }}>
            <input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} placeholder="or type the code, e.g. 7KQ2MX" maxLength={8} />
            <button type="submit" className="secondary" disabled={busy || code.length < 4}>Go</button>
          </form>
          {busy && <p className="soft">Looking up…</p>}
          <hr />
          <button type="button" className="link" onClick={() => setScreen({ k: "signal" })}>📶 Report no mobile signal here</button>
        </main>
      )}

      {screen.k === "scan" && <Scanner onResult={(s) => void open(s)} onCancel={home} onError={setErr} />}

      {screen.k === "asset" && (
        <AssetScreen t={t} asset={screen.asset} reporting={!!screen.reporting} setErr={setErr}
          onReportAnyway={() => setScreen({ ...screen, reporting: true })}
          onDone={(title, body, ticket) => setScreen({ k: "done", title, body, ticket })} />
      )}

      {screen.k === "signal" && (
        <SignalScreen setErr={setErr} onDone={(title, body) => setScreen({ k: "done", title, body })} onCancel={home} />
      )}

      {screen.k === "done" && (
        <main className="done">
          <div className="tick">✓</div>
          <h2>{screen.title}</h2>
          {screen.ticket && <p className="ref">Complaint #{shortId(screen.ticket)}</p>}
          <p className="soft">{screen.body}</p>
          <button type="button" className="secondary" onClick={home}>{t("again", "Report another")}</button>
        </main>
      )}
    </div>
  );
}

function Scanner({ onResult, onCancel, onError }: { onResult: (s: Scanned) => void; onCancel: () => void; onError: (e: string) => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const cb = useRef({ onResult, onCancel, onError });
  cb.current = { onResult, onCancel, onError };
  useEffect(() => {
    const { onResult, onCancel, onError } = cb.current;
    const ac = new AbortController();
    if (!navigator.mediaDevices?.getUserMedia) {
      onError(window.isSecureContext ? "This browser has no camera access. Use “Upload QR image”."
        : "The camera only works on https or localhost. Use your phone's camera app, or “Upload QR image”.");
      onCancel();
      return;
    }
    scanCamera(video.current!, ac.signal)
      .then((text) => {
        if (text === null) return;
        const s = parse(text);
        if (s) onResult(s);
        else { onError("That QR code is not a CivicTrack code."); onCancel(); }
      })
      .catch(() => { onError("Camera not available or permission denied. Use “Upload QR image”."); onCancel(); });
    return () => ac.abort();
  }, []);
  return (
    <main>
      <h1>Point at the QR code</h1>
      <div className="viewfinder"><video ref={video} playsInline muted /><span className="frame" /></div>
      <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
    </main>
  );
}

function SignalPicker({ value, onChange, consent, setConsent }: {
  value: number | null; onChange: (v: number | null) => void; consent: boolean; setConsent: (b: boolean) => void;
}) {
  return (
    <fieldset className="signal">
      <legend>Mobile signal at this spot? (optional)</legend>
      <div className="chips">
        {SIGNAL.map((s) => (
          <button key={s.v} type="button" className={value === s.v ? "chip on" : "chip"} onClick={() => onChange(value === s.v ? null : s.v)}>
            {s.label}
          </button>
        ))}
      </div>
      {value !== null && (
        <label className="consent">
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          Share this signal reading and my approximate location (rounded to 50 m) to map coverage gaps.
        </label>
      )}
    </fieldset>
  );
}

async function sendSignal(bars: number, fix: Fix, asset_id?: string) {
  const body = {
    client_event_id: `sig-${uuid()}`, geom: { lon: fix.lon, lat: fix.lat }, gps_accuracy_m: Math.round(fix.accuracy),
    t: new Date().toISOString(), consent_id: await consentFor("signal_sample"), bars_reported: bars,
    effective_type: netType(), device_class: "pwa", asset_id: asset_id ?? null,
  };
  try {
    await call("/v1/reach/signal-samples", { method: "POST", json: body });
  } catch (e) {
    if (e instanceof ApiError && e.status < 500) throw e;
    await enqueue("/v1/reach/signal-samples", body);
  }
}

function AssetScreen({ t, asset, reporting, setErr, onReportAnyway, onDone }: {
  t: (k: string, f?: string) => string; asset: QrAsset; reporting: boolean; setErr: (e: string | null) => void;
  onReportAnyway: () => void; onDone: (title: string, body: string, ticket?: string | null) => void;
}) {
  const [fault, setFault] = useState<string | null>(null);
  const [bars, setBars] = useState<number | null>(null);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const state = asset.open_ticket_state;
  const verifying = state === "VERIFYING" || state === "CLAIMED_FIXED";

  async function report() {
    if (!fault) return;
    setBusy(true);
    setErr(null);
    const fix = await locate(8000);
    const body = {
      client_event_id: `rep-${uuid()}`, kind: "citizen_report", asset_id: asset.asset_id, channel: "qr_pwa",
      t: new Date().toISOString(), value: { fault_code: fault },
      ...(fix ? { geom: { lon: fix.lon, lat: fix.lat }, gps_accuracy_m: Math.round(fix.accuracy) } : {}),
    };
    try {
      if (bars !== null && consent && fix) await sendSignal(bars, fix, asset.asset_id).catch(() => undefined);
      const r = await call("/v1/ingest/report", { method: "POST", json: body });
      const ticket = r.headers.get("X-CT-Ticket-Id");
      onDone("Complaint registered", "The maintenance team can see it now. Scan this QR code again later to check progress.", ticket);
    } catch (e) {
      if (e instanceof ApiError && e.status < 500) setErr(e.message);
      else {
        await enqueue("/v1/ingest/report", body);
        onDone(t("offline.title"), t("offline.body"));
      }
    } finally {
      setBusy(false);
    }
  }

  async function confirm(vote: "works" | "broken") {
    setBusy(true);
    setErr(null);
    const fix = await locate(8000);
    const body = {
      client_event_id: `conf-${uuid()}`, kind: "citizen_confirmation", ticket_id: asset.open_ticket_id, // one target
      channel: "qr_pwa", t: new Date().toISOString(), vote,
      ...(fix ? { geom: { lon: fix.lon, lat: fix.lat }, gps_accuracy_m: Math.round(fix.accuracy) } : {}),
    };
    try {
      await call("/v1/ingest/confirmation", { method: "POST", json: body });
      onDone("Thank you", vote === "works" ? "Your confirmation helps close the complaint." :
        "We told the team it is still broken. It will be reopened if others agree.", asset.open_ticket_id);
    } catch (e) {
      if (e instanceof ApiError && e.status < 500) setErr(e.message);
      else {
        await enqueue("/v1/ingest/confirmation", body);
        onDone(t("offline.title"), t("offline.body"));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <main>
      <div className="asset">
        <p className="soft small">{CLASS[asset.asset_class] ?? asset.asset_class} · code {asset.short_code}</p>
        <h1>{asset.name}</h1>
      </div>

      {verifying && !reporting ? (
        <>
          <div className="notice">A technician says this was repaired. <strong>Is it working now?</strong></div>
          <div className="two">
            <button type="button" className="good big" disabled={busy} onClick={() => void confirm("works")}>👍 {t("works", "It's working")}</button>
            <button type="button" className="bad big" disabled={busy} onClick={() => void confirm("broken")}>👎 {t("still_broken", "Still broken")}</button>
          </div>
        </>
      ) : state && IN_PROGRESS[state] && !reporting ? (
        <>
          <div className="notice">Already reported: {IN_PROGRESS[state]}.</div>
          <button type="button" className="secondary" onClick={onReportAnyway}>Add my report too</button>
        </>
      ) : (
        <>
          <h2>{t("home.title", "What's wrong?")}</h2>
          <div className="grid">
            {FAULTS.map((f) => (
              <button key={f.code} type="button" className={fault === f.code ? "tile on" : "tile"} onClick={() => setFault(f.code)}>
                <span aria-hidden>{f.emoji}</span>{t(`fault.${f.code}`)}
              </button>
            ))}
          </div>
          <SignalPicker value={bars} onChange={setBars} consent={consent} setConsent={setConsent} />
          <button type="button" className="primary big" disabled={!fault || busy} onClick={() => void report()}>
            {busy ? "Sending…" : "Submit complaint"}
          </button>
          <p className="soft small">Your location is attached if you allow it. No name or phone number is collected.</p>
        </>
      )}
    </main>
  );
}

function SignalScreen({ setErr, onDone, onCancel }: { setErr: (e: string | null) => void; onDone: (t: string, b: string) => void; onCancel: () => void }) {
  const [bars, setBars] = useState<number | null>(0);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  async function send() {
    if (bars === null || !consent) return;
    setBusy(true);
    setErr(null);
    const fix = await locate(20000);
    if (!fix) {
      setErr("Location is needed to map a blind spot. Allow location access and try again.");
      setBusy(false);
      return;
    }
    try {
      await sendSignal(bars, fix);
      onDone("Signal report saved", navigator.onLine ? "It now appears on the coverage map." :
        "Saved on this phone. It is sent automatically when you have signal again.");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main>
      <h1>Mobile signal here</h1>
      <p className="soft">Stand where you are checking. Works even with no signal: it is sent when you are back online.</p>
      <SignalPicker value={bars} onChange={setBars} consent={consent} setConsent={setConsent} />
      <button type="button" className="primary big" disabled={bars === null || !consent || busy} onClick={() => void send()}>
        {busy ? "Getting location…" : "Save signal report"}
      </button>
      <button type="button" className="link" onClick={onCancel}>Cancel</button>
    </main>
  );
}
