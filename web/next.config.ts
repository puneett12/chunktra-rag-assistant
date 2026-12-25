import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

const base: NextConfig = {
  turbopack: {
    rules: { "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" } },
  },
};

export default function config(phase: string): NextConfig {
  // Built, it is plain files: Python stays the only server.
  if (phase !== PHASE_DEVELOPMENT_SERVER) return { ...base, output: "export" };
  // While developing, /api goes to the Python API, so the browser sees one site
  // and the API never has to accept requests from other websites.
  const api = process.env.API_URL ?? "http://127.0.0.1:8001";
  return {
    ...base,
    rewrites: async () => [{ source: "/api/:path*", destination: `${api}/:path*` }],
    // The first question loads the models and can take a minute; the default is 30 s.
    // Uploads are up to 25 MB; more than this would arrive cut short.
    experimental: { proxyTimeout: 180_000, proxyClientMaxBodySize: "30mb" },
  };
}
