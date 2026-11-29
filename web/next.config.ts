import type { NextConfig } from "next";

// Security headers (CSP, HSTS, ...) are added in Part 6 step 4 alongside the backend ones.
const config: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  typedRoutes: false,
};

export default config;
