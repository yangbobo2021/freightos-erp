// SPDX-FileCopyrightText: 2026 yangbobo2021
// CI checks every staff entry in a separate, disposable operator workspace.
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
