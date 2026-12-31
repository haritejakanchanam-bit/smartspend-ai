import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  use: {
    baseURL: process.env.E2E_BASE_URL || "http://127.0.0.1:5173",
    channel: "msedge",
    headless: true,
    trace: "off",
    // Staging support: set STAGING_E2E_URL to enable staging tests
    // STAGING_E2E_URL=https://smartspend-api-staging.onrender.com
  },
  projects: [
    {
      name: "desktop-edge",
      use: { viewport: { width: 1280, height: 800 } },
    },
    {
      name: "mobile-edge",
      use: { viewport: { width: 390, height: 844 } },
    },
  ],
});
