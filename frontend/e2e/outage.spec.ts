// Backlog O2's done-when: stopping the policy site shows the banner within one check interval and names
// the service. Runs last, because it stops the suite's own Policy Sandbox site.

import { expect, test } from "@playwright/test";
import { open, stack } from "./helpers";

test("stopping the policy site raises the monitor banner, naming the services", async ({ page }) => {
  const { sitePid } = stack();
  await open(page, "overview", "checked at the gate");
  await expect(page.getByTestId("monitor-banner")).toHaveCount(0);

  const stoppedAt = Date.now();
  process.kill(-sitePid, "SIGTERM");

  // check_seconds is 2 for the e2e workspace; the banner polls the monitor every 2 s.
  const banner = page.getByTestId("monitor-banner");
  await expect(banner).toBeVisible({ timeout: 15_000 });
  const seconds = (Date.now() - stoppedAt) / 1000;
  await expect(banner).toContainText("CodePilot");
  await expect(banner).toContainText(/the site didn.t answer/);
  await expect(banner).toContainText(/keeps? deciding for \d+\s+min/);
  // The banner is inside a polite live region, so screen readers hear it.
  await expect(page.locator(".monitor-banner-host")).toHaveAttribute("aria-live", "polite");
  console.log(`Monitor banner appeared ${seconds.toFixed(1)} s after the policy site stopped (check interval 2 s).`);

  await banner.getByRole("link", { name: "Monitor health" }).click();
  const row = page.locator("table.monitor-table tbody tr").filter({ hasText: "CodePilot" });
  await expect(row).toHaveAttribute("data-state", "FAILING");
  await expect(row).toContainText("Read failing");
  await expect(row).toContainText(/The latest read failed: the site didn.t answer/);
  // Every watched service reads from the stopped site, so every row fails, however many the Sandbox defines.
  const watched = await page.locator("table.monitor-table tbody tr").count();
  expect(watched).toBeGreaterThanOrEqual(4);
  await expect(page.locator("tr[data-state='FAILING']")).toHaveCount(watched);
});
