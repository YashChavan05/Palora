import { defineConfig } from "@playwright/test";

// Run the backend first (see README), then: npx playwright install chromium && npm run test:e2e
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8080", trace: "retain-on-failure" },
  webServer: { command: "npm run dev", url: "http://localhost:8080", reuseExistingServer: true, timeout: 60_000 },
});
