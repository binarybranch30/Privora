import { expect, type APIRequestContext, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

export const WS = "e2e";

export type StackState = { dir: string; passcode: string; sitePid: number; sitePort: number };

export function stack(): StackState {
  const path = process.env.E2E_STATE;
  if (!path) throw new Error("E2E_STATE is not set: run the suite with `npm run e2e` so the global setup starts the stack");
  return JSON.parse(readFileSync(path, "utf8")) as StackState;
}

/** GET a dashboard API path through the Next proxy, with the browser context's session cookie. */
export async function get<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(`/api/ws/${WS}/${path}`);
  expect(response.status(), `GET ${path}`).toBe(200);
  return await response.json() as T;
}

/** Open a section and wait until the dashboard has signed in and rendered it. */
export async function open(page: Page, view: string, heading?: string | RegExp) {
  await page.goto(`/#/${WS}/${view}`);
  await expect(page.locator("main h1").first()).toBeVisible();
  if (heading) await expect(page.locator("main h1").first()).toContainText(heading);
}

export type Overview = { counts: Record<string, number>; waiting: number; workload: { active: boolean };
  providers: { id: string; name: string; status: string; fetch_status: string; current_version: number | null }[] };
export type Task = { id: string; status: string; reason: string | null; updated_at: string; delivered_at: string | null;
  provider: { id: string }; resource: { classification: string }; rerouted_from?: { id: string } | null;
  receipt?: { receiver: string | null } | null };
