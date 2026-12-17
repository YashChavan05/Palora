import { expect, test, type Page } from "@playwright/test";

// Visits every screen and exercises its main action; fails on any uncaught page error or console error.
const watch = (page: Page) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error") errors.push(`console: ${m.text()}`); });
  return errors;
};

test("every page works without errors", async ({ page }) => {
  const errors = watch(page);
  await page.goto("/");  // landing page: scroll through so every in-view animation runs
  await page.mouse.wheel(0, 6000);
  await expect(page.getByText("Core Features")).toBeVisible();
  await page.goto("/auth?tab=signup");
  await page.getByPlaceholder("Your name").fill("Tour");
  await page.getByPlaceholder("you@example.com").fill(`tour-${Date.now()}@example.com`);
  for (const p of await page.getByPlaceholder("••••••••").all()) await p.fill("tour-password-123");
  await page.getByRole("button", { name: "Create Account" }).click();
  await expect(page.getByRole("heading", { name: /Welcome back/ })).toBeVisible();

  // create from template
  await page.goto("/create-companion");
  await page.getByRole("button", { name: /Mentor/ }).click();
  await page.getByLabel("Companion name").fill("Arjun");
  await page.getByRole("button", { name: "Create companion" }).click();
  await expect(page).toHaveURL(/chat\?id=/, { timeout: 20_000 });
  const chatUrl = page.url();

  // chat
  const reply = page.waitForResponse((r) => r.url().endsWith("/messages") && r.request().method() === "POST");
  await page.getByPlaceholder(/Message Arjun/).fill("I have a big exam on Monday, any tips?");
  await page.getByRole("button", { name: "Send" }).click();
  expect(await (await reply).text()).toContain('"type": "done"');
  await expect(page.getByText(/exam on Monday/).first()).toBeVisible();

  // dashboard lists the companion; edit + knowledge base
  await page.goto("/dashboard");
  await expect(page.getByText("Arjun").first()).toBeVisible();
  const id = new URL(chatUrl).searchParams.get("id");
  const comp = await page.evaluate(async (chatId) => {
    const t = localStorage.getItem("token");
    const r = await fetch(`http://localhost:8000/chats/${chatId}`, { headers: { Authorization: `Bearer ${t}` } });
    return (await r.json()).companion_id as string;
  }, id);
  await page.goto(`/companions/${comp}/edit`);
  await page.getByPlaceholder("Title").fill("Exam plan");
  await page.getByPlaceholder("Paste notes here…").fill("Maths exam Monday 9am in Hall B. Topics: calculus, vectors.");
  await page.getByRole("button", { name: "Add to knowledge" }).click();
  await expect(page.getByText("Exam plan")).toBeVisible();
  await page.getByRole("button", { name: "Delete Exam plan" }).click();
  await expect(page.getByText("Exam plan")).toHaveCount(0);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL(/companions$/);

  // memories: add, search
  await page.goto("/memories");
  await page.getByRole("button", { name: /Add memory/ }).click();
  await page.getByPlaceholder(/Priya is getting married/).fill("User's favourite subject is physics");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("User's favourite subject is physics")).toBeVisible();
  await page.getByPlaceholder(/Search by meaning/).fill("science");
  await expect(page.getByText(/physics/).first()).toBeVisible();

  // insights, settings, voice call
  await page.goto("/insights");
  await expect(page.getByRole("heading", { name: /Mood insights/ })).toBeVisible();
  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
  await expect(page.getByText("Push notifications")).toBeVisible();
  await page.goto(`/voice-call?id=${comp}`);
  await expect(page.getByRole("heading", { name: "Arjun" })).toBeVisible();

  // anonymous chat (logged-out page)
  await page.goto("/anonymous-chat");
  await page.getByPlaceholder(/Type your message anonymously/).fill("hi there, how are you?");
  await page.keyboard.press("Enter");
  await expect(page.getByText(/hi there, how are you/)).toBeVisible();

  expect(errors.filter((e) => !/favicon|ERR_ABORTED/.test(e))).toEqual([]);
});
