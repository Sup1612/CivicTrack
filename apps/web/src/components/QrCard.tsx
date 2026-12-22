"use client";
import { useEffect, useRef, useState } from "react";
import QRCode from "qrcode";
import { api, citizenAppUrl, type Asset } from "@/lib/api";
import { ASSET_CLASSES } from "@/lib/labels";

interface Link { short_code: string; token: string }

/** QR image for one asset. The code opens the citizen app on this asset's complaint page. */
export function QrCard({ asset }: { asset: Asset }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [link, setLink] = useState<Link | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const url = link ? `${citizenAppUrl()}/r/${link.token}` : "";

  useEffect(() => {
    setLink(null);
    api<Link>(`/v1/qr/${asset.id}/link`).then(setLink).catch((e: Error) => setErr(e.message));
  }, [asset.id]);

  useEffect(() => {
    const c = canvas.current;
    if (!c || !link) return;
    // A printable sticker: QR + asset name + short code (typed in by people without a camera).
    const W = 600, H = 760;
    c.width = W;
    c.height = H;
    const ctx = c.getContext("2d")!;
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = "#0f3d5c";
    ctx.fillRect(0, 0, W, 70);
    ctx.fillStyle = "#fff";
    ctx.font = "bold 28px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Scan to report a problem", W / 2, 46);
    const qr = document.createElement("canvas");
    QRCode.toCanvas(qr, url, { width: 460, margin: 1, errorCorrectionLevel: "M" }, (e) => {
      if (e) { setErr(e.message); return; }
      ctx.drawImage(qr, (W - 460) / 2, 95);
      ctx.fillStyle = "#0f172a";
      ctx.font = "bold 30px system-ui, sans-serif";
      ctx.fillText(asset.name.slice(0, 32), W / 2, 610);
      ctx.font = "22px system-ui, sans-serif";
      ctx.fillStyle = "#475569";
      ctx.fillText(ASSET_CLASSES[asset.asset_class] ?? asset.asset_class, W / 2, 645);
      ctx.font = "bold 40px ui-monospace, monospace";
      ctx.fillStyle = "#0f3d5c";
      ctx.fillText(`Code ${link.short_code}`, W / 2, 705);
      ctx.font = "16px system-ui, sans-serif";
      ctx.fillStyle = "#64748b";
      ctx.fillText("CivicTrack", W / 2, 740);
    });
  }, [link, url, asset.name, asset.asset_class]);

  function download() {
    const c = canvas.current;
    if (!c || !link) return;
    const a = document.createElement("a");
    a.href = c.toDataURL("image/png");
    a.download = `qr-${link.short_code}-${asset.name.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}.png`;
    a.click();
  }

  if (err) return <p className="text-sm text-red-700">QR unavailable: {err}</p>;
  return (
    <div className="space-y-3">
      <canvas ref={canvas} className="w-full max-w-[260px] rounded-lg border border-[var(--rule)]" />
      {link && (
        <>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="ct-btn" onClick={download}>Download QR (PNG)</button>
            <a className="ct-btn-ghost no-underline" href={url} target="_blank" rel="noreferrer">Open citizen page</a>
          </div>
          <p className="break-all text-xs text-[var(--ink-soft)]">
            Short code <strong className="font-mono text-[var(--ink)]">{link.short_code}</strong> · {url}
          </p>
        </>
      )}
    </div>
  );
}
