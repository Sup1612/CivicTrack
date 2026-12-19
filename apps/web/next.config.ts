import type { NextConfig } from "next";
const config: NextConfig = { reactStrictMode: true, transpilePackages: ["@civictrack/ui", "@civictrack/contracts-ts"] };
export default config;
