// SPDX-FileCopyrightText: 2026 yangbobo2021
import { defineConfig } from "@playwright/test"
import { randomBytes } from "node:crypto"
// The runner and any replacement workers share only a fresh disposable test account.
process.env.PORTFOLD_TEST_RUN_PASSWORD ??= randomBytes(24).toString("hex")

const baseURL = "http://127.0.0.1:18467"
// New workflows run with forwarding alone by default. Operator suites use a fresh database.
const operators =
  /\/(?:borders|cartage|cartons|counts|driverkit|driverpay|duty|energy|entries|equipment|field|fleet|hauling|inventory|liner|lowvalue|principal|rail\w+|receiving|rent|river\w+|road\w+|routing|shifts|supply|tariff|transit|trips|yard\w+)\.spec\.ts$/
const extended = process.env.PORTFOLD_BROWSER_PROFILE === "operator"
export default defineConfig({
  testDir: "./tests",
  ...(extended ? { testMatch: operators } : { testIgnore: operators }),
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60000,
  expect: { timeout: 6000 },
  reporter: "list",
  use: {
    baseURL,
    viewport: { width: 1440, height: 960 },
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
    channel: process.env.PORTFOLD_BROWSER || undefined,
    actionTimeout: 7000,
    screenshot: "only-on-failure",
  },
  webServer: {
    command: "../.venv/bin/python ../scripts/browser_server.py",
    url: baseURL + "/api/health/",
    timeout: 600000,
    reuseExistingServer: false,
    gracefulShutdown: { signal: "SIGTERM", timeout: 3000 },
  },
})
