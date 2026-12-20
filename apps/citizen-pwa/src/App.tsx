import { useCallback, useEffect, useMemo, useState } from "react";
import {
  enqueue,
  flush,
  pendingCount,
  startQueueWorker,
} from "./lib/queue";
import en from "./locales/en.json";
import kn from "./locales/kn.json";
import hi from "./locales/hi.json";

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

type Step = "home" | "sent" | "offline";

function uuid(): string {
  if (typeof crypto !== "undefined" && crypto.randomUUID) return crypto.randomUUID();
  return `ct-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function loadLang(): Lang {
  try {
    const s = localStorage.getItem("ct-lang");
    if (s === "kn" || s === "hi" || s === "en") return s;
  } catch { /* ignore */ }
  return "en";
}

export default function App() {
  const [lang, setLang] = useState<Lang>("en");
  const [step, setStep] = useState<Step>("home");
  const [pending, setPending] = useState(0);
  const [online, setOnline] = useState(
    typeof navigator !== "undefined" ? navigator.onLine : true
  );
  const [lastMsg, setLastMsg] = useState("");

  const t = useMemo(() => {
    const cat = CATALOGS[lang];
    return (key: string) => (cat as Record<string, string>)[key] ?? key;
  }, [lang]);

  useEffect(() => {
    setLang(loadLang());
    startQueueWorker();
    const refresh = () => void pendingCount().then(setPending);
    refresh();
    const onOnline = () => {
      setOnline(true);
      void flush().then((r) => {
        setPending(r.remaining);
        if (r.sent > 0) setLastMsg(`Sent ${r.sent}`);
      });
    };
    const onOffline = () => setOnline(false);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    const id = setInterval(refresh, 5000);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      clearInterval(id);
    };
  }, []);

  const switchLang = (l: Lang) => {
    setLang(l);
    try {
      localStorage.setItem("ct-lang", l);
    } catch { /* ignore */ }
  };

  const report = useCallback(
    async (faultCode: string) => {
      const client_event_id = uuid();
      const body = {
        client_event_id,
        kind: "citizen_report",
        fault_code: faultCode,
        channel: "qr_pwa",
        t: new Date().toISOString(),
      };

      const saveOffline = async (msg: string) => {
        await enqueue("/v1/ingest/report", body);
        setPending(await pendingCount());
        setStep("offline");
        setLastMsg(msg);
      };

      if (!navigator.onLine) {
        await saveOffline(t("offline.body"));
        return;
      }

      try {
        const res = await fetch(
          `${import.meta.env.VITE_API_BASE ?? "http://localhost:8000"}/v1/ingest/report`,
          {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-Client-Event-Id": client_event_id,
            },
            body: JSON.stringify(body),
          }
        );
        if (res.ok || res.status === 409) {
          setStep("sent");
          setLastMsg(t("sent.body"));
        } else {
          await saveOffline(t("offline.body"));
        }
      } catch {
        await saveOffline(t("offline.body"));
      }
    },
    [t]
  );

  return (
    <div
      style={{
        minHeight: "100dvh",
        background: "var(--sheet, #E8EEEA)",
        color: "var(--ink, #14243A)",
        fontFamily: '"Public Sans", "Noto Sans Kannada", "Noto Sans Devanagari", system-ui, sans-serif',
        padding: "1.25rem",
        maxWidth: 420,
        margin: "0 auto",
      }}
    >
      {/* Lang picker */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: "1rem",
        }}
      >
        <span
          style={{
            fontFamily: '"Bricolage Grotesque", system-ui, sans-serif',
            fontWeight: 700,
            fontSize: 15,
            letterSpacing: "-0.02em",
          }}
        >
          {t("app.name")}
        </span>
        <div style={{ display: "flex", gap: 4 }}>
          {(["en", "kn", "hi"] as Lang[]).map((l) => (
            <button
              key={l}
              type="button"
              onClick={() => switchLang(l)}
              style={{
                border: "1px solid var(--rule, #C6D0CA)",
                background:
                  lang === l
                    ? "color-mix(in srgb, var(--contour, #9C6B3C) 15%, transparent)"
                    : "var(--sheet-raised, #F4F7F4)",
                borderRadius: 4,
                padding: "0.25rem 0.5rem",
                fontSize: 12,
                fontWeight: 600,
                cursor: "pointer",
                color: "inherit",
                textTransform: "uppercase",
              }}
            >
              {l}
            </button>
          ))}
        </div>
      </div>

      {!online && (
        <div
          role="status"
          style={{
            background:
              "color-mix(in srgb, var(--claimed, #C98700) 16%, transparent)",
            border: "1px solid color-mix(in srgb, var(--claimed, #C98700) 45%, var(--rule, #C6D0CA))",
            borderRadius: 10,
            padding: "0.55rem 0.75rem",
            marginBottom: "1rem",
            fontSize: 14,
            fontWeight: 500,
            display: "flex",
            alignItems: "center",
            gap: 8,
          }}
        >
          <span
            style={{
              width: 8,
              height: 8,
              borderRadius: "50%",
              background: "var(--claimed, #C98700)",
              flexShrink: 0,
            }}
          />
          {t("offline.banner")}
          {pending > 0 ? ` · ${pending}` : ""}
        </div>
      )}

      {step === "home" && (
        <>
          <header style={{ marginBottom: "1.25rem" }}>
            <h1
              style={{
                fontSize: "1.55rem",
                fontWeight: 600,
                margin: 0,
                fontFamily:
                  '"Bricolage Grotesque", "Noto Sans Kannada", "Noto Sans Devanagari", system-ui, sans-serif',
                letterSpacing: "-0.02em",
                lineHeight: 1.25,
              }}
            >
              {t("home.title")}
            </h1>
            <p
              style={{
                margin: "0.35rem 0 0",
                fontSize: 14,
                color: "var(--ink-soft, #4A5B70)",
              }}
            >
              {t("home.subtitle")}
            </p>
          </header>

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "1fr 1fr",
              gap: 12,
            }}
          >
            {FAULTS.map((f) => (
              <button
                key={f.code}
                type="button"
                onClick={() => void report(f.code)}
                style={{
                  minHeight: 96,
                  borderRadius: 12,
                  border: "1px solid var(--rule, #C6D0CA)",
                  background: "var(--sheet-raised, #F4F7F4)",
                  fontSize: 15,
                  fontWeight: 560,
                  cursor: "pointer",
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: 8,
                  color: "inherit",
                  boxShadow: "0 1px 0 color-mix(in srgb, var(--ink) 4%, transparent)",
                  WebkitTapHighlightColor: "transparent",
                }}
              >
                <span style={{ fontSize: 28 }} aria-hidden>
                  {f.emoji}
                </span>
                {t(`fault.${f.code}`)}
              </button>
            ))}
          </div>
        </>
      )}

      {(step === "sent" || step === "offline") && (
        <div style={{ textAlign: "center", paddingTop: "2.5rem" }}>
          <div
            style={{
              width: 64,
              height: 64,
              borderRadius: "50%",
              background:
                step === "sent"
                  ? "var(--verified, #1C7A66)"
                  : "var(--claimed, #C98700)",
              margin: "0 auto 1.25rem",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              color: "#fff",
              fontSize: 28,
              fontWeight: 700,
            }}
            aria-hidden
          >
            {step === "sent" ? "✓" : "↓"}
          </div>
          <h2
            style={{
              fontSize: "1.35rem",
              fontWeight: 600,
              margin: "0 0 0.4rem",
              fontFamily:
                '"Bricolage Grotesque", "Noto Sans Kannada", "Noto Sans Devanagari", system-ui, sans-serif',
            }}
          >
            {step === "sent" ? t("sent.title") : t("offline.title")}
          </h2>
          <p
            style={{
              color: "var(--ink-soft, #4A5B70)",
              margin: "0 0 1.25rem",
              lineHeight: 1.45,
            }}
          >
            {lastMsg || (step === "sent" ? t("sent.body") : t("offline.body"))}
          </p>
          {step === "offline" && (
            <p style={{ fontSize: 14, color: "var(--ink-soft, #4A5B70)" }}>
              <a
                href="sms:56767?body=ATM%20FAULT"
                style={{
                  color: "var(--contour, #9C6B3C)",
                  fontWeight: 600,
                }}
              >
                {t("offline.sms")}
              </a>
            </p>
          )}
          <button
            type="button"
            onClick={() => setStep("home")}
            style={{
              marginTop: "1.75rem",
              padding: "0.85rem 1.6rem",
              borderRadius: 10,
              border: "1px solid var(--rule, #C6D0CA)",
              background: "var(--sheet-raised, #F4F7F4)",
              fontSize: 15,
              fontWeight: 600,
              cursor: "pointer",
              color: "inherit",
              minWidth: 160,
            }}
          >
            {t("again")}
          </button>
        </div>
      )}
    </div>
  );
}
