import { defineConfig, devices } from "@playwright/test";

/**
 * Config only for this foundation pass -- deliberately not built out with a
 * real suite yet (see the scaffold scope). Runs against the Vite dev server;
 * once Tauri-specific e2e is needed, `tauri-driver` + WebDriverIO is the
 * documented path for testing the packaged native shell, which Playwright
 * cannot drive directly.
 */
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  reporter: "html",
  use: {
    baseURL: "http://localhost:1420",
    trace: "on-first-retry",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: "pnpm dev",
    url: "http://localhost:1420",
    reuseExistingServer: !process.env.CI,
  },
});
