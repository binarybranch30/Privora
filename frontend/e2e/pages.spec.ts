// Page checks against the stack the demo flow left running: accessibility (U1), phone and projector
// layouts (U2), Monitor health (O2) and the Integrations page (I12, with a mocked API where the backend
// on this branch doesn't serve it).

import { expect, test, type Page } from "@playwright/test";
import { contrastFailures, horizontalOverflow, runningAnimations, smallNumbers } from "./audit";
import { open, WS } from "./helpers";

const VIEWS = [
  ["overview", "checked at the gate"], ["services", "Services"], ["changes", "Policy changes"], ["transitions", "Upcoming changes"], ["fallbacks", "Fallbacks"], ["autopilot", "protected before it leaves"],
  ["review", "Review queue"], ["activity", "Activity"], ["rules", "Rule"], ["monitor", "Monitor health"],
  ["observability", "Observability"], ["integrations", "Integrations"],
] as const;

async function prefer(page: Page, theme: "light" | "dark", motion: "calm" | "full" = "calm") {
  await page.addInitScript(([theme, motion]) => {
    try { localStorage.setItem("privora-theme", theme); localStorage.setItem("privora-motion", motion); } catch { /* blocked */ }
  }, [theme, motion]);
}

async function settle(page: Page) {
  // Let entrance transitions and the first polls finish.
  await page.waitForTimeout(900);
}

for (const theme of ["light", "dark"] as const) {
  test(`text meets WCAG AA contrast on every section in the ${theme} theme`, async ({ page }) => {
    await prefer(page, theme);
    const report: string[] = [];
    for (const [view, heading] of VIEWS) {
      await open(page, view, heading);
      await settle(page);
      for (const failure of await contrastFailures(page)) {
        report.push(`${view}: "${failure.text}" (${failure.where}) ${failure.ratio}:1 < ${failure.needed}:1, ${failure.fg} on ${failure.bg}`);
      }
    }
    await page.keyboard.press("ControlOrMeta+k");
    await expect(page.getByRole("dialog", { name: "Command menu" })).toBeVisible();
    await settle(page);
    for (const failure of await contrastFailures(page, ".palette")) report.push(`command menu: "${failure.text}" ${failure.ratio}:1 < ${failure.needed}:1`);
    expect(report, report.join("\n")).toEqual([]);
  });
}

test("the command menu works by keyboard alone, with visible focus", async ({ page }) => {
  await prefer(page, "light");
  await open(page, "overview");
  const trigger = page.getByRole("button", { name: "Open the command menu" });
  await trigger.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Command menu" });
  await expect(dialog).toBeVisible();
  const search = dialog.getByRole("combobox", { name: "Search" });
  await expect(search).toBeFocused();
  // The search box shows a focus ring even though the input itself has no outline.
  const ring = await dialog.locator(".palette-input").evaluate(node => getComputedStyle(node).boxShadow);
  expect(ring).not.toBe("none");
  await page.keyboard.type("monitor");
  await expect(dialog.getByRole("option", { name: "Monitor health" })).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(`#/${WS}/monitor$`));
  await expect(page.locator("main h1")).toContainText("Monitor health");
  await expect(dialog).toBeHidden();

  // ⌘K / Ctrl+K toggles it; Escape closes it and focus returns to where it was.
  await trigger.focus();
  await page.keyboard.press("ControlOrMeta+k");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("ArrowDown");
  await expect(search).toHaveAttribute("aria-activedescendant", /pi-nav:services/);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(trigger).toBeFocused();
});

test("the sections are reachable by Tab with a visible focus indicator", async ({ page }) => {
  await prefer(page, "dark");
  await open(page, "overview");
  await page.locator("body").focus();
  const skip = page.getByRole("link", { name: "Skip to content" });
  await page.keyboard.press("Tab");
  await expect(skip).toBeFocused();
  for (let index = 0; index < 4; index += 1) await page.keyboard.press("Tab");
  const focused = page.locator(":focus");
  const outline = await focused.evaluate(node => { const style = getComputedStyle(node); return `${style.outlineStyle} ${style.outlineWidth}`; });
  expect(outline).toMatch(/^solid [2-9]/);
  // Enter on the skip link moves focus into the main content.
  await skip.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#main")).toBeFocused();
});

test("the live board announces decisions politely, in summary", async ({ page }) => {
  await prefer(page, "light");
  await open(page, "overview");
  const status = page.locator(".live-board [role='status']");
  await expect(status).toHaveAttribute("aria-live", "polite");
  await expect(status).toHaveText(/delivered|held|stopped|No new decisions/, { timeout: 30_000 });
  // The busy row list itself is not a live region (it would interrupt a screen reader constantly).
  await expect(page.locator(".live-board ul[aria-live]")).toHaveCount(0);
});

for (const how of ["reduced motion", "calm motion"] as const) {
  test(`${how} stops all decorative animation, including the gate scene and typewriter`, async ({ page }) => {
    if (how === "reduced motion") {
      await page.emulateMedia({ reducedMotion: "reduce" });
      await open(page, "overview");
    } else {
      await prefer(page, "light", "full");
      await open(page, "overview");
      await page.getByRole("button", { name: "Full motion" }).click();
      await expect(page.getByRole("button", { name: "Full motion" })).toHaveAttribute("aria-pressed", "false");
    }
    await expect(page.locator("html")).toHaveAttribute("data-motion", "calm");
    await page.waitForTimeout(1500);
    expect(await runningAnimations(page)).toEqual([]);
    await expect(page.locator(".stage .token")).toHaveCount(0);
    // Titles appear whole at once.
    await page.goto(`/#/${WS}/services`);
    await expect(page.locator(".crumbs b [aria-hidden='true']")).toHaveText("Services");
  });
}

test("no section scrolls sideways on a 375 px phone", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await prefer(page, "light");
  const report: string[] = [];
  for (const [view, heading] of VIEWS) {
    await open(page, view, heading);
    await settle(page);
    const result = await horizontalOverflow(page);
    if (result.scrolls) report.push(`${view}: ${result.offenders.join(", ")}`);
  }
  expect(report, report.join("\n")).toEqual([]);
  // The sections stay reachable from the rail.
  await expect(page.getByRole("navigation", { name: "Sections" }).getByRole("link")).toHaveCount(VIEWS.length);
});

test("tablet width (768 px) keeps every section usable", async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  await prefer(page, "dark");
  for (const [view, heading] of VIEWS) {
    await open(page, view, heading);
    await settle(page);
    expect((await horizontalOverflow(page)).scrolls, `${view} scrolls sideways at 768 px`).toBe(false);
  }
});

test("every number on the overview is at least 14 px on a 1280×720 projector", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await prefer(page, "dark");
  await open(page, "overview");
  await settle(page);
  expect(await smallNumbers(page, "main")).toEqual([]);
  expect((await horizontalOverflow(page)).scrolls).toBe(false);
});

test("monitor health lists every watched page as healthy while the site is up", async ({ page }) => {
  await prefer(page, "light");
  await open(page, "monitor", "Monitor health");
  const rows = page.locator("table.monitor-table tbody tr");
  // Every watched Sandbox service, however many the registry defines (the vault has no terms page).
  const watched = ((await (await page.request.get(`/api/ws/${WS}/overview`)).json()).providers as { policy_url: string | null }[])
    .filter(provider => provider.policy_url).length;
  expect(watched).toBeGreaterThanOrEqual(4);
  await expect(rows).toHaveCount(watched);
  await expect(page.locator("tr[data-state='OK']")).toHaveCount(watched);
  await expect(page.getByTestId("monitor-banner")).toHaveCount(0);
  const codepilot = rows.filter({ hasText: "CodePilot" });
  await expect(codepilot).toContainText("Read normally");
  await codepilot.getByRole("button", { name: "Read CodePilot’s terms now" }).click();
  await expect(page.getByRole("status").filter({ hasText: "CodePilot’s terms were read" })).toBeVisible();
});

test("observability: a real failed request shows up in the counts and the log", async ({ page }) => {
  await prefer(page, "light");
  await open(page, "observability", "Observability");   // signs in; page.request then shares the session
  const failed = page.getByTestId("obs-failed");
  await expect(failed).toBeVisible();
  const before = Number((await failed.textContent())?.replace(/[^0-9]/g, ""));
  // A judge-style action: open a task that doesn't exist. The server answers 404 and records it.
  expect((await page.request.get(`/api/ws/${WS}/tasks/no-such-task-e2e`)).status()).toBe(404);
  await expect.poll(async () => Number((await failed.textContent())?.replace(/[^0-9]/g, "")), { timeout: 10_000 }).toBeGreaterThan(before);
  const log = page.locator("table.obs-log");
  await expect(log).toContainText("GET /api/tasks/{task_id}");
  await expect(log).not.toContainText("no-such-task-e2e");
  await expect(page.locator("table.obs-table")).toContainText("GET /api/overview");
  expect(Number((await page.getByTestId("obs-active").textContent())?.replace(/[^0-9]/g, ""))).toBeGreaterThanOrEqual(1);
});

test("integrations: the page reads the real API, and says so when a server has none", async ({ page }) => {
  // This stack serves the integrations API (off-by-default features report as not set up).
  await open(page, "integrations", "Integrations");   // signs in; page.request then shares the session
  const real = await page.request.get(`/api/ws/${WS}/integrations`);
  expect(real.status()).toBe(200);
  await expect(page.getByTestId("integrations-unavailable")).toHaveCount(0);
  await expect(page.getByRole("list", { name: "Tokens" }).or(page.getByText(/no tokens/i)).first()).toBeVisible();

  // An older server without the API: the page says so instead of failing.
  await page.route(`**/api/ws/${WS}/integrations`, route => route.fulfill({ status: 404, json: { detail: "Not Found" } }));
  await page.reload();
  await expect(page.getByTestId("integrations-unavailable")).toContainText("Integrations aren’t available on this server");
});

test("integrations: health, test event, delivery log and tokens against the API contract", async ({ page }) => {
  const calls: { method: string; path: string; body: unknown }[] = [];
  let tokens = [{ id: "tok_1", name: "n8n digest", scopes: ["read"], created_at: new Date(Date.now() - 3600_000).toISOString(), last_used_at: null as string | null }];
  const now = new Date().toISOString();
  await page.route(`**/api/ws/${WS}/integrations`, route => route.fulfill({ json: {
    webhooks: [
      { name: "n8n", host: "n8n.example.test", events: ["work.held", "policy.changed"], last: { at: now, status: 200, error: null } },
      { name: "slack-relay", host: "hooks.example.test", events: ["work.held"], last: { at: now, status: 500, error: "HTTP 500 from hooks.example.test" } },
    ],
    tokens, email: { configured: false }, voice: { configured: true },
    deliveries: [
      { id: 2, at: now, event: "work.held", target: "slack-relay", status: 500, attempts: 3, error: "HTTP 500 from hooks.example.test" },
      { id: 1, at: now, event: "work.held", target: "n8n", status: 200, attempts: 1, error: null },
    ],
  } }));
  await page.route(`**/api/ws/${WS}/integrations/test`, async route => {
    calls.push({ method: route.request().method(), path: "integrations/test", body: route.request().postDataJSON() });
    await route.fulfill({ json: { delivered: true, status: 200, error: null } });
  });
  await page.route(`**/api/ws/${WS}/tokens`, async route => {
    const body = route.request().postDataJSON() as { name: string; scopes: string[] };
    calls.push({ method: route.request().method(), path: "tokens", body });
    tokens = [...tokens, { id: "tok_2", name: body.name, scopes: body.scopes, created_at: new Date().toISOString(), last_used_at: null }];
    await route.fulfill({ json: { id: "tok_2", token: "pvt_test_only_0123456789abcdef" } });
  });
  await page.route(`**/api/ws/${WS}/tokens/*`, async route => {
    calls.push({ method: route.request().method(), path: new URL(route.request().url()).pathname, body: null });
    tokens = tokens.filter(token => !route.request().url().endsWith(token.id));
    await route.fulfill({ json: { revoked: true } });
  });
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);

  await open(page, "integrations", "Integrations");
  // A failing webhook shows red with its last error; a healthy one doesn't.
  const failing = page.getByTestId("webhook-slack-relay");
  await expect(failing).toHaveClass(/block/);
  await expect(failing).toContainText("Failing");
  await expect(failing).toContainText("HTTP 500 from hooks.example.test");
  await expect(page.getByTestId("webhook-n8n")).toContainText("Healthy");
  await expect(page.getByText("Configured")).toBeVisible();
  await expect(page.getByText("Not set up")).toBeVisible();

  // Send a test event.
  await page.getByTestId("webhook-n8n").getByRole("button", { name: "Send test event" }).click();
  await expect(page.getByTestId("webhook-n8n").getByRole("status")).toHaveText("Signed test event delivered (HTTP 200).");
  expect(calls[0]).toEqual({ method: "POST", path: "integrations/test", body: { target: "n8n" } });

  // Delivery log.
  const log = page.getByRole("table").filter({ has: page.locator("caption", { hasText: "Event deliveries" }) });
  await expect(log.locator("tbody tr")).toHaveCount(2);
  await expect(log.locator("tbody tr").first()).toContainText("Failed");

  // Create a token: the secret is shown once, with a copy button.
  await page.getByLabel("Name").fill("Escalation bot");
  await page.getByRole("checkbox", { name: /Cancel held work/ }).check();
  await page.getByRole("button", { name: "Create token" }).click();
  expect(calls[1]).toEqual({ method: "POST", path: "tokens", body: { name: "Escalation bot", scopes: ["read", "tasks:cancel"] } });
  const secret = page.getByRole("dialog", { name: /Copy the token for Escalation bot/ });
  await expect(secret.getByTestId("new-token")).toHaveValue("pvt_test_only_0123456789abcdef");
  await secret.getByRole("button", { name: "Copy" }).click();
  await expect(secret.getByRole("status")).toHaveText("Copied to the clipboard.");
  await secret.getByRole("button", { name: "I’ve stored it" }).click();
  await expect(secret).toBeHidden();
  await expect(page.getByText("pvt_test_only_0123456789abcdef")).toHaveCount(0);
  await expect(page.getByRole("list", { name: "Tokens" })).toContainText("Escalation bot");

  // Revoke asks first; "Keep it" changes nothing.
  await page.getByRole("button", { name: "Revoke n8n digest" }).click();
  const confirm = page.getByRole("alertdialog", { name: "Revoke n8n digest?" });
  await expect(confirm.getByRole("button", { name: "Keep it" })).toBeFocused();
  await confirm.getByRole("button", { name: "Keep it" }).click();
  expect(calls.filter(call => call.method === "DELETE")).toEqual([]);
  await page.getByRole("button", { name: "Revoke n8n digest" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Revoke token" }).click();
  await expect(page.getByRole("alertdialog")).toBeHidden();
  expect(calls.at(-1)).toEqual({ method: "DELETE", path: `/api/ws/${WS}/tokens/tok_1`, body: null });
  await expect(page.getByRole("list", { name: "Tokens" })).not.toContainText("n8n digest");
});
