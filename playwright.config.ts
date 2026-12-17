import { defineConfig } from "@playwright/test";

// Run the backend first (see README), then: npx playwright install chromium && npm run test:e2e
export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  workers: 1, // the Groq free tier rate-limits parallel AI calls
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8080", trace: "retain-on-failure", screenshot: "only-on-failure", channel: process.env.E2E_CHANNEL },
  webServer: { command: "npm run dev", url: "http://localhost:8080", reuseExistingServer: true, timeout: 60_000 },
});
