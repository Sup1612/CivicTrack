import type { NextConfig } from "next";

// The browser calls /v1/* on this origin; Next forwards it to the API (no CORS, works from any host name).
const API = process.env.CT_API_INTERNAL ?? "http://localhost:8000";

const config: NextConfig = {
  reactStrictMode: true,
  transpilePackages: ["@civictrack/ui", "@civictrack/contracts-ts"],
  async rewrites() {
    return [{ source: "/v1/:path*", destination: `${API}/v1/:path*` }];
  },
};
export default config;
