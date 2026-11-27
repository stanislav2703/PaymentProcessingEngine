import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  timeout: 60_000,
  use: {
    baseURL: process.env.PPE_BASE_URL ?? "http://localhost:8787",
    channel: process.env.PPE_CHROMIUM_CHANNEL,
    trace: "retain-on-failure",
    ...devices["Desktop Chrome"],
    viewport: { width: 1360, height: 900 },
  },
});
