// SPDX-FileCopyrightText: 2026 yangbobo2021
import { defineConfig } from "@playwright/test"

const baseURL = "http://127.0.0.1:18467"
export default defineConfig({
  testDir: "./tests",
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
    timeout: 45000,
    reuseExistingServer: false,
    gracefulShutdown: { signal: "SIGTERM", timeout: 3000 },
  },
})
