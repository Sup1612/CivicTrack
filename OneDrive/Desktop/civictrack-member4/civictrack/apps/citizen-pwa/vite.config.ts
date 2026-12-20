import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";
export default defineConfig({
  plugins: [react(), VitePWA({ registerType: "autoUpdate", workbox: { navigateFallback: "/index.html" },
    manifest: { name: "CivicTrack", short_name: "CivicTrack", display: "standalone", theme_color: "#14243A", background_color: "#E8EEEA", icons: [] } })],
});
