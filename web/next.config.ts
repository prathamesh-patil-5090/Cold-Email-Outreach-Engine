import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Local ops UI must read the live sheet on every visit, not a prerendered shell.
  cacheComponents: false,
  partialPrefetching: false,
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
