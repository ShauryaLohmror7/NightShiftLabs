import { defineConfig } from "@playwright/test"

const fixturesOnly = process.env.B15_FIXTURES_ONLY === "1"
export default defineConfig({
  testDir: "./e2e",
  testMatch: fixturesOnly ? "smoke.spec.ts" : "*.spec.ts",
  workers: 1,
  retries: 0,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:3215",
    browserName: "chromium",
    viewport: { width: 1920, height: 1080 },
    reducedMotion: "reduce",
    serviceWorkers: "block",
  },
  webServer: [
    { command: "../scripts/nightshift-delivery.sh api", url: "http://127.0.0.1:8215/api/fixtures", reuseExistingServer: false },
    { command: "../scripts/nightshift-delivery.sh web", url: "http://127.0.0.1:3215", reuseExistingServer: false },
  ],
})
