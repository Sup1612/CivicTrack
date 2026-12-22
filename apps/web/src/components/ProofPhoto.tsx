"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

/** Loads a processed photo through the API (needs the auth header, so no plain <img src>). */
export function ProofPhoto({ mediaId }: { mediaId: string }) {
  const [src, setSrc] = useState<string | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "processing">("loading");
  useEffect(() => {
    let url: string | null = null;
    let live = true;
    let tries = 0;
    const load = () =>
      api<Blob>(`/v1/media/${mediaId}/view`)
        .then((b) => { if (!live) return; url = URL.createObjectURL(b); setSrc(url); setState("ready"); })
        .catch(() => { if (!live) return; setState("processing"); if (tries++ < 20) setTimeout(load, 3000); });
    load();
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [mediaId]);
  if (state === "ready" && src)
    return (
      <a href={src} target="_blank" rel="noreferrer">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={src} alt="Repair proof" className="max-h-64 rounded-lg border border-[var(--rule)] object-cover" />
      </a>
    );
  return (
    <div className="grid h-40 w-56 place-items-center rounded-lg border border-dashed border-[var(--rule)] text-xs text-[var(--ink-soft)]">
      {state === "loading" ? "Loading photo…" : "Photo is being processed (faces blurred)…"}
    </div>
  );
}
