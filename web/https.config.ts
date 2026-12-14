// SPDX-FileCopyrightText: 2026 yangbobo2021
import { defineConfig } from "@playwright/test"

const baseURL = "https://localhost:18443"
if (!process.env.PORTFOLD_TEST_RUN_PASSWORD || !process.env.NODE_EXTRA_CA_CERTS)
  throw new Error("Use the isolated server rehearsal with a temporary certificate")

export default defineConfig({
  testDir: "./tests",
  testMatch: /\/(00-export|billing|billruns|billflow|prebill|journal|metrics|scans)\.spec\.ts$/,
  // This instance has been bootstrapped by the deployment operator.
  grepInvert: /initialize once, inspect training routes/,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120000,
  expect: { timeout: 10000 },
  reporter: "list",
  use: {
    baseURL,
    extraHTTPHeaders: { Origin: baseURL },
    viewport: { width: 1440, height: 960 },
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
    actionTimeout: 12000,
  },
})
