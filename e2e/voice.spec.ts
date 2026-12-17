import { expect, test } from "@playwright/test";
import path from "path";

// Real voice call: the browser's microphone plays e2e/fixtures/utterance.wav; speech-to-text and the reply are real.
test.use({
  permissions: ["microphone"],
  launchOptions: { args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
    `--use-file-for-fake-audio-capture=${path.resolve("e2e/fixtures/utterance.wav")}`] },
});

test("voice call: speech is transcribed and the companion replies", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/auth?tab=signup");
  await page.getByPlaceholder("Your name").fill("Caller");
  await page.getByPlaceholder("you@example.com").fill(`call-${Date.now()}@example.com`);
  for (const p of await page.getByPlaceholder("••••••••").all()) await p.fill("call-password-123");
  await page.getByRole("button", { name: "Create Account" }).click();
  await page.waitForURL(/dashboard/);
  await page.goto("/create-companion");
  await page.getByLabel("Companion name").fill("Maya");
  await page.getByRole("button", { name: "Create companion" }).click();
  await page.waitForURL(/chat\?id=/);

  await page.goto("/voice-call");
  await page.getByRole("button", { name: "Start call" }).click();
  await expect(page.getByText(/You: .*interview prep/i)).toBeVisible({ timeout: 45_000 });
  await expect(page.locator("p.text-base").first()).not.toBeEmpty({ timeout: 45_000 });
  await page.getByRole("button", { name: "End call" }).click();
  await page.getByRole("button", { name: "View transcript" }).click();
  await expect(page.getByText(/interview prep/i).first()).toBeVisible();
  expect(errors).toEqual([]);
});
