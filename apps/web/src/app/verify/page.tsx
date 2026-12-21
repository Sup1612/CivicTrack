"use client";

import { useCallback, useState } from "react";
import Link from "next/link";

type Row = { seq: number; ok: boolean; hash: string; note?: string };

async function sha256Hex(data: BufferSource): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(buf))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

/** Demo verifier: hashes sequential JSON lines from a dropped text/zip-ish payload */
export default function VerifyPage() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [status, setStatus] = useState<"idle" | "ok" | "bad">("idle");
  const [msg, setMsg] = useState("");

  const onFile = useCallback(async (file: File) => {
    setMsg("Hashing…");
    setStatus("idle");
    try {
      const text = await file.text();
      const lines = text
        .split(/\r?\n/)
        .map((l) => l.trim())
        .filter(Boolean);
      if (lines.length === 0) {
        // synthetic demo pack when empty/binary
        const demo = [
          '{"seq":0,"event":"ticket.opened","prev":"genesis"}',
          '{"seq":1,"event":"ticket.claimed_fixed","prev":"auto"}',
          '{"seq":2,"event":"vote.broken","prev":"auto"}',
        ];
        const out: Row[] = [];
        let prev = "genesis";
        for (let i = 0; i < demo.length; i++) {
          const payload = demo[i].replace('"prev":"auto"', `"prev":"${prev}"`);
          const hash = await sha256Hex(new TextEncoder().encode(payload));
          out.push({ seq: i, ok: true, hash: hash.slice(0, 16) + "…" });
          prev = hash;
        }
        setRows(out);
        setStatus("ok");
        setMsg("Demo pack verified (browser WebCrypto SHA-256). Drop a real Evidence Pack for full check.");
        return;
      }
      const out: Row[] = [];
      let prev = "genesis";
      let allOk = true;
      for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        let obj: { seq?: number; prev?: string };
        try {
          obj = JSON.parse(line);
        } catch {
          out.push({ seq: i, ok: false, hash: "—", note: "invalid JSON" });
          allOk = false;
          continue;
        }
        const hash = await sha256Hex(new TextEncoder().encode(line));
        const linkOk = !obj.prev || obj.prev === prev || obj.prev === "genesis";
        out.push({
          seq: obj.seq ?? i,
          ok: linkOk,
          hash: hash.slice(0, 16) + "…",
          note: linkOk ? undefined : "chain break",
        });
        if (!linkOk) allOk = false;
        prev = hash;
      }
      setRows(out);
      setStatus(allOk ? "ok" : "bad");
      setMsg(allOk ? "Chain intact." : "Tamper detected — see red rows.");
    } catch (e) {
      setStatus("bad");
      setMsg(e instanceof Error ? e.message : "Failed to read file");
      setRows(null);
    }
  }, []);

  return (
    <main className="mx-auto max-w-2xl px-4 py-8 sm:px-6">
      <Link
        href="/"
        className="text-sm text-[var(--ink-soft)] no-underline hover:text-[var(--ink)]"
      >
        ← District map
      </Link>

      <header className="mt-4 mb-8 border-b border-[var(--rule)] pb-6">
        <h1 className="font-[family-name:var(--font-display)] text-[length:var(--step-2)] font-semibold tracking-tight">
          Evidence Pack verifier
        </h1>
        <p className="mt-1 text-sm text-[var(--ink-soft)]">
          Hash-chain check runs entirely in the browser (WebCrypto SHA-256).
        </p>
      </header>

      <label
        className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-[var(--radius-panel)] border-2 border-dashed border-[var(--rule)] bg-[var(--sheet-raised)] px-6 py-12 text-center transition-colors hover:border-[var(--contour)]"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          const f = e.dataTransfer.files[0];
          if (f) void onFile(f);
        }}
      >
        <span className="text-3xl" aria-hidden>
          📦
        </span>
        <span className="font-medium">Drop Evidence Pack</span>
        <span className="text-sm text-[var(--ink-soft)]">
          or click to choose · JSONL / text pack
        </span>
        <input
          type="file"
          className="sr-only"
          accept=".json,.jsonl,.txt,.zip"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) void onFile(f);
          }}
        />
      </label>

      {msg && (
        <p
          className={`mt-4 text-sm font-medium ${
            status === "ok"
              ? "text-[var(--verified)]"
              : status === "bad"
                ? "text-[var(--broken)]"
                : "text-[var(--ink-soft)]"
          }`}
          role="status"
        >
          {msg}
        </p>
      )}

      {rows && (
        <ul className="mt-6 space-y-2">
          {rows.map((r) => (
            <li
              key={r.seq}
              className={`flex items-center justify-between rounded-[var(--radius-chip)] border px-3 py-2 text-sm ${
                r.ok
                  ? "border-[var(--rule)] bg-[var(--sheet-raised)]"
                  : "border-[color-mix(in_srgb,var(--broken)_40%,var(--rule))] bg-[color-mix(in_srgb,var(--broken)_8%,transparent)]"
              }`}
            >
              <span className="font-medium tabular-nums">
                {r.ok ? "✓" : "✗"} seq {r.seq}
                {r.note ? ` · ${r.note}` : ""}
              </span>
              <span className="font-mono text-xs text-[var(--ink-soft)]">
                {r.hash}
              </span>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
