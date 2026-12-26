import { defineConfig, devices } from "@playwright/test";

/**
 * Starts the API and the built interface on their own ports and database, so a run never touches development data:
 *   createdb wanger_e2e && npm run build && WANGER_DATABASE_URL=postgresql+psycopg://…/wanger_e2e npm run e2e
 * Set E2E_URL to test an installation that is already running (it must be disposable: the tests create organizations).
 */
const url = process.env.E2E_URL ?? "http://localhost:4175", api = "http://localhost:8175";
export default defineConfig({
  testDir: "e2e", timeout: 90_000, expect: { timeout: 10_000 }, fullyParallel: true, workers: 3, retries: 0,
  forbidOnly: !!process.env.CI, reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: { baseURL: url, actionTimeout: 15_000, trace: "retain-on-failure", screenshot: "only-on-failure", locale: "en-GB", timezoneId: "UTC" },
  globalSetup: "./e2e/setup.ts",
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1366, height: 850 } } },
    { name: "tablet", use: { ...devices["Desktop Chrome"], viewport: { width: 820, height: 1180 }, hasTouch: true }, testMatch: /pages\.spec/ },
    { name: "phone", use: { ...devices["Pixel 7"] }, testMatch: /(pages|offline)\.spec/ },
  ],
  webServer: process.env.E2E_URL ? undefined : [
    { command: "uv run alembic upgrade head && uv run uvicorn wanger.main:app --port 8175", cwd: "../api", url: `${api}/api/v1/health`, reuseExistingServer: false,
      env: { WANGER_PUBLIC_URL: url, WANGER_ALLOWED_ORIGINS: JSON.stringify([url]), WANGER_RATE_LIMIT_ENABLED: "false", WANGER_STORAGE_PATH: "../../.e2e-files" } },
    { command: "npx vite preview --port 4175 --strictPort", url, reuseExistingServer: false, env: { WANGER_API_URL: api } },
  ],
});
