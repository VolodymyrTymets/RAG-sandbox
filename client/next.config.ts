import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  // A self-contained server in .next/standalone, so the production image holds only the traced runtime node_modules, no dev packages and no source (RAG-8.1, ADR-155).
  // Start it with `node server.js`: `next start` is unsupported with this setting.
  output: "standalone",
  cacheComponents: true,
  partialPrefetching: true,
  experimental: {
    // Action requests are capped at 1 MB by default. The upload page sends a file of up to 1 MiB plus multipart overhead (RAG-7.2, ADR-153).
    serverActions: { bodySizeLimit: "2mb" },
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
