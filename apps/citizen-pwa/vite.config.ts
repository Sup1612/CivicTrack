import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

// The app calls /v1/* on its own origin; Vite forwards it to the API, so it works on localhost and on a phone
// opening http://<this-computer's-IP>:5173 alike (no CORS, no hard-coded API host).
const API = process.env.CT_API_INTERNAL ?? "http://localhost:8000";

export default defineConfig({
  server: { host: true, port: 5173, proxy: { "/v1": { target: API, changeOrigin: true } } },
  preview: { host: true, port: 5173, proxy: { "/v1": { target: API, changeOrigin: true } } },
  plugins: [react(), VitePWA({ registerType: "autoUpdate",
    workbox: { navigateFallback: "/index.html", navigateFallbackDenylist: [/^\/v1\//] },
    manifest: { name: "CivicTrack – Report a problem", short_name: "CivicTrack", display: "standalone",
      theme_color: "#0f3d5c", background_color: "#f4f6f8", icons: [] } })],
});
