import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  use: {
    baseURL: process.env.E2E_BASE_URL || "http://127.0.0.1:5173",
    // Local Windows runs use the installed Edge build; CI (Ubuntu)
    // installs Chromium via `playwright install --with-deps chromium`,
    // so only request the msedge channel on win32.
    channel: process.platform === "win32" ? "msedge" : undefined,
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
      name: "tablet-portrait",
      use: { viewport: { width: 768, height: 1024 } },
    },
    {
      name: "tablet-landscape",
      use: { viewport: { width: 1024, height: 768 } },
    },
    {
      name: "mobile-edge",
      use: { viewport: { width: 390, height: 844 } },
    },
  ],
});
