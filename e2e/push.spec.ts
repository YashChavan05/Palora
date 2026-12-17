import { chromium, expect, test } from "@playwright/test";
import os from "os";
import path from "path";

// Real Web Push round trip: needs VAPID keys in the backend .env and network access to the browser's push service.
// Push doesn't work in private profiles, so this uses a normal (persistent) profile.
// Run with:  $env:E2E_PUSH=1; $env:E2E_CHANNEL="msedge"; npx playwright test push
test.skip(!process.env.E2E_PUSH, "set E2E_PUSH=1 to run");

test("push subscription is created and a push reaches the service worker", async () => {
  const ctx = await chromium.launchPersistentContext(path.join(os.tmpdir(), `palora-push-${Date.now()}`), {
    channel: process.env.E2E_CHANNEL, baseURL: "http://localhost:8080", permissions: ["notifications"],
  });
  const page = await ctx.newPage();
  try {
    await page.goto("/auth?tab=signup");
    await page.getByPlaceholder("Your name").fill("Push");
    await page.getByPlaceholder("you@example.com").fill(`push-${Date.now()}@example.com`);
    for (const p of await page.getByPlaceholder("••••••••").all()) await p.fill("push-password-123");
    await page.getByRole("button", { name: "Create Account" }).click();
    await page.waitForURL(/dashboard/);

    await page.goto("/settings");
    const sw = page.getByRole("group", { name: "Push notifications" }).getByRole("switch");
    await sw.click();
    await expect(sw).toHaveAttribute("aria-checked", "true", { timeout: 20_000 });

    const token = await page.evaluate(() => localStorage.getItem("token"));
    const r = await page.request.post("http://127.0.0.1:8000/push/test", { headers: { Authorization: `Bearer ${token}` } });
    expect(await r.json()).toEqual({ sent: 1 });
    await expect.poll(() => page.evaluate(async () =>
      (await (await navigator.serviceWorker.ready).getNotifications()).map((n) => n.title)), { timeout: 30_000 })
      .toContain("Palora");
  } finally {
    await ctx.close();
  }
});
