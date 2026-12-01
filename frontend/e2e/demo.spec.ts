// The demo, end to end, against a real stack: start the team → a judge publishes "may train" for CodePilot
// on the Policy Sandbox site → CodePilot's confidential work is held while other work continues → open the
// policy change → approve it with evidence → the held work is released.

import { expect, test } from "@playwright/test";
import { get, open, stack, WS, type Overview, type Task } from "./helpers";

test("a judge's policy edit holds only the affected work until a reviewer approves it", async ({ page, browser }) => {
  const { passcode, sitePort } = stack();

  // 1. Open the dashboard and start the team.
  await open(page, "overview", "checked at the gate");
  await expect.poll(async () => (await get<Overview>(page.request, "overview")).providers.every(item => item.status === "APPROVED"),
    { message: "every Sandbox service reads 'meets your rule' at baseline", timeout: 60_000 }).toBe(true);
  await page.getByRole("button", { name: "Start Privora" }).click();
  await expect(page.getByRole("button", { name: "Pause the organization" })).toBeVisible();
  await expect.poll(async () => (await get<Overview>(page.request, "overview")).counts.DELIVERED ?? 0,
    { message: "the team's work is delivered", timeout: 90_000 }).toBeGreaterThan(2);

  // 2. A judge publishes "may train" for CodePilot through the Policy Sandbox site.
  const site = await browser.newContext({ ignoreHTTPSErrors: true, baseURL: `https://127.0.0.1:${sitePort}` });
  const editor = await site.newPage();
  await editor.goto("/edit/codepilot");
  await editor.getByPlaceholder("Passcode").fill(passcode);
  await editor.getByRole("button", { name: "Sign in" }).click();
  await editor.getByText("Need an idea?").click();
  await editor.getByRole("button", { name: /We may use customer content to train and improve our AI models/ }).click();
  await editor.getByRole("button", { name: "Publish revision" }).click();
  await expect(editor.getByText(/Revision \d+ is live/)).toBeVisible();
  const editedAt = Date.now();

  // 3. The held count rises in the dashboard while public work and other services continue.
  await expect.poll(async () => (await get<Overview>(page.request, "overview")).waiting,
    { message: "CodePilot's confidential work is held", timeout: 120_000 }).toBeGreaterThan(0);
  await expect(page.getByRole("link", { name: "Open the review queue" })).toBeVisible();
  await expect(page.locator(".nav .badge")).toBeVisible();
  const held = await get<Task[]>(page.request, "tasks?status=WAITING_POLICY&limit=200");
  expect(held.length).toBeGreaterThan(0);
  for (const task of held) {
    expect(task.provider.id).toBe("codepilot");
    expect(task.resource.classification).toBe("CONFIDENTIAL");
    expect(task.reason).toBe("TRAINING_ALLOWED");
  }
  await expect.poll(async () => {
    const delivered = await get<Task[]>(page.request, "tasks?status=DELIVERED&limit=100");
    return delivered.filter(task => new Date(task.delivered_at ?? task.updated_at).getTime() > editedAt + 3000
      && (task.provider.id !== "codepilot" || task.resource.classification === "PUBLIC")).length;
  }, { message: "other work keeps being delivered while CodePilot is held", timeout: 120_000 }).toBeGreaterThan(0);

  // 4. Open the policy change from the overview.
  await page.getByRole("link", { name: /Latest policy change/ }).click();
  await expect(page).toHaveURL(new RegExp(`#/${WS}/changes/\\d+`));
  await expect(page.locator(".headline")).toContainText("CodePilot");
  await expect(page.locator(".headline")).toContainText("may train its AI models on your content");
  await expect(page.getByText("held for CodePilot", { exact: true })).toBeVisible();

  // 5. Approve the version with evidence.
  await page.getByRole("button", { name: "Review and approve" }).click();
  await page.getByPlaceholder(/What did you verify/).fill("Our enterprise agreement with CodePilot, section 4, excludes our content from training.");
  await page.getByRole("button", { name: /Approve version \d+/ }).click();
  await expect(page.getByRole("status").filter({ hasText: "Approved. Held work resumes now." })).toBeVisible();

  // 6. The held work is released and delivered.
  await expect.poll(async () => (await get<Overview>(page.request, "overview")).waiting,
    { message: "nothing is held after the approval", timeout: 60_000 }).toBe(0);
  await expect.poll(async () => {
    const statuses = await Promise.all(held.map(async task => (await get<Task>(page.request, `tasks/${task.id}`)).status));
    return statuses.filter(status => status !== "DELIVERED");
  }, { message: "every task that was held is delivered", timeout: 90_000 }).toEqual([]);
  const released = await get<Task>(page.request, `tasks/${held[0].id}`);
  expect(released.reason).toBe("ADMIN_ATTESTED");

  await open(page, "overview");
  await expect(page.getByText("Nothing is waiting")).toBeVisible();
  await site.close();
});
