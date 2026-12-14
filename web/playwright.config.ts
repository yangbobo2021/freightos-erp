// SPDX-FileCopyrightText: 2026 yangbobo2021
import { defineConfig } from "@playwright/test"
import { readFileSync } from "node:fs"
import { randomBytes } from "node:crypto"
// The runner and any replacement workers share only a fresh disposable test account.
process.env.PORTFOLD_TEST_RUN_PASSWORD ??= randomBytes(24).toString("hex")

const baseURL = "http://127.0.0.1:18467"
// New workflows run with forwarding alone by default. Operator suites use a fresh database.
const suites: string[] = JSON.parse(
  readFileSync(new URL("./operator-suites.json", import.meta.url), "utf8"),
)
const operators = new RegExp("/(?:" + suites.join("|") + ")\\.spec\\.ts$")
const profile = process.env.PORTFOLD_BROWSER_PROFILE || "base"
const inventory = profile === "inventory" && process.argv.includes("--list")
if (!inventory && !["base", "operator"].includes(profile))
  throw new Error("Choose a browser test profile")
export default defineConfig({
  testDir: "./tests",
  ...(inventory ? {} : profile === "operator" ? { testMatch: operators } : { testIgnore: operators }),
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60000,
  expect: { timeout: 6000 },
  reporter:
    process.env.PORTFOLD_CHECK_REVISION && profile === "base" && !process.argv.includes("--list")
      ? [["list"], ["./verification.ts"]]
      : "list",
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
    // The server creates a new database and applies every migration before binding.
    // Budget this separately from each interaction's timeout on a shared CI worker.
    timeout: 20 * 60 * 1000,
    reuseExistingServer: false,
    gracefulShutdown: { signal: "SIGTERM", timeout: 3000 },
  },
})
