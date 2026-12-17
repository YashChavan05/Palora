import { expect, test } from "@playwright/test";

// Full user journey against a running backend: sign up -> create companion -> chat -> memories -> settings.
test("sign up, create a companion, chat and see memories", async ({ page }) => {
  const email = `e2e-${Date.now()}@example.com`;
  await page.goto("/auth?tab=signup");
  await page.getByPlaceholder("Your name").fill("E2E Tester");
  await page.getByPlaceholder("you@example.com").fill(email);
  for (const p of await page.getByPlaceholder("••••••••").all()) await p.fill("e2e-password-123");
  await page.getByRole("button", { name: "Create Account" }).click();
  await expect(page).toHaveURL(/dashboard/);

  await page.goto("/create-companion");
  await page.getByRole("button", { name: /Best friend/ }).click();
  await page.getByLabel("Companion name").fill("Maya");
  await page.getByRole("button", { name: "Create companion" }).click();
  await expect(page).toHaveURL(/chat/, { timeout: 20_000 });

  const box = page.getByPlaceholder(/Message Maya/);
  const reply = page.waitForResponse((r) => r.url().endsWith("/messages") && r.request().method() === "POST");
  await box.fill("My sister Priya lives in Bangalore and I love hiking");
  await box.press("Enter");
  await (await reply).finished();
  expect(await (await reply).text()).toContain('"type": "done"');

  // memories are extracted in the background after the reply
  await expect(async () => {
    await page.goto("/memories");
    await expect(page.getByText(/Priya/).first()).toBeVisible({ timeout: 3_000 });
  }).toPass({ timeout: 60_000 });
  await page.goto("/settings");
  await expect(page.getByText("Push notifications")).toBeVisible();
});

test("protected pages redirect to login", async ({ page }) => {
  await page.goto("/memories");
  await expect(page).toHaveURL(/auth/);
});
