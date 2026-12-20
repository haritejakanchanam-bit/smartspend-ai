import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  use: {
    baseURL:
      process.env.PLAYWRIGHT_BASE_URL ||
      process.env.E2E_BASE_URL ||
      "http://localhost:5173",
    channel: "msedge",
    headless: true,
    trace: "off",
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
