import { defineConfig, devices } from "@playwright/test";

// End-to-end suite: `npm run e2e`. The global setup starts its own throwaway stack on ports 3130–3132
// (see e2e/global-setup.ts) and never touches the live demo. Projects run in order: the demo flow first,
// then page checks against the state it left, then the outage check, which stops the policy site.
export default defineConfig({
  testDir: "./e2e",
  outputDir: "test-results",
  globalSetup: "./e2e/global-setup.ts",
  timeout: 240_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: Boolean(process.env.CI),
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: "http://127.0.0.1:3130",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
    ...devices["Desktop Chrome"],
  },
  projects: [
    { name: "demo", testMatch: /demo\.spec\.ts/ },
    { name: "pages", testMatch: /pages\.spec\.ts/, dependencies: ["demo"] },
    { name: "outage", testMatch: /outage\.spec\.ts/, dependencies: ["pages"] },
  ],
});
