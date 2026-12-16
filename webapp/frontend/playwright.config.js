import { defineConfig, devices } from "@playwright/test";

// UI end-to-end tests for the admin panel. They run against an already-running
// dev stack (panel on :8090, Keycloak on :8081, API on :8000); start it with
//   docker compose -f dev/docker-compose.yml up -d
// from the repository root before running `npm run test:e2e`.
export default defineConfig({
  testDir: "./tests/e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  // The suite shares one backend/Keycloak, so run serially.
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["html", { outputFolder: "playwright-report", open: "never" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL || "http://127.0.0.1:8090",
    headless: true,
    ignoreHTTPSErrors: true,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
