import jsQR from "jsqr";

/** What a CivicTrack QR carries: {citizen app}/r/<token>. Plain 6-character short codes also work. */
export type Scanned = { token: string } | { code: string };

export function parse(text: string): Scanned | null {
  const t = text.trim();
  const m = t.match(/\/r\/([A-Za-z0-9._~-]{8,})\/?(?:[?#].*)?$/); // tokens look like ct1.<id>.<mac>
  if (m) return { token: m[1] };
  if (/^[A-Za-z0-9]{4,8}$/.test(t)) return { code: t.toUpperCase() };
  return null;
}

function decodeCanvas(c: HTMLCanvasElement): string | null {
  const ctx = c.getContext("2d", { willReadFrequently: true })!;
  const img = ctx.getImageData(0, 0, c.width, c.height);
  return jsQR(img.data, img.width, img.height, { inversionAttempts: "attemptBoth" })?.data ?? null;
}

/** Decode a QR code from an uploaded picture (screenshot, downloaded PNG, or photo of a sticker). */
export async function decodeFile(file: File): Promise<string | null> {
  const bmp = await createImageBitmap(file);
  // Try a few sizes: big photos decode better scaled down, small PNGs as they are.
  for (const max of [1200, 800, 1600, 2400]) {
    const s = Math.min(1, max / Math.max(bmp.width, bmp.height));
    const c = document.createElement("canvas");
    c.width = Math.round(bmp.width * s);
    c.height = Math.round(bmp.height * s);
    c.getContext("2d")!.drawImage(bmp, 0, 0, c.width, c.height);
    const r = decodeCanvas(c);
    if (r) return r;
  }
  return null;
}

/** Live camera scan; resolves with the first QR text, or null if stopped. */
export function scanCamera(video: HTMLVideoElement, signal: AbortSignal): Promise<string | null> {
  return new Promise((resolve, reject) => {
    let stream: MediaStream | null = null;
    const c = document.createElement("canvas");
    const stop = (v: string | null) => {
      stream?.getTracks().forEach((t) => t.stop());
      video.srcObject = null;
      resolve(v);
    };
    signal.addEventListener("abort", () => stop(null));
    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: "environment" }, audio: false })
      .then(async (s) => {
        stream = s;
        video.srcObject = s;
        await video.play();
        const tick = () => {
          if (signal.aborted) return;
          if (video.videoWidth) {
            c.width = video.videoWidth;
            c.height = video.videoHeight;
            c.getContext("2d", { willReadFrequently: true })!.drawImage(video, 0, 0);
            const r = decodeCanvas(c);
            if (r) return stop(r);
          }
          requestAnimationFrame(tick);
        };
        tick();
      })
      .catch(reject);
  });
}
