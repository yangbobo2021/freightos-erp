// SPDX-FileCopyrightText: 2026 yangbobo2021
// Full front-door census runs in its own disposable browser server. Normal CI
// runs the static cross-check and representative interactive journeys.
import { defineConfig } from "@playwright/test"
import main from "./playwright.config"
export default defineConfig({
  ...main,
  testDir: "./checks",
  testIgnore: [],
  testMatch: "**/destinations.spec.ts",
  timeout: 90 * 60 * 1000,
  reporter: "list",
})
