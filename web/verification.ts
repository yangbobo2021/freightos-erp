// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { FullResult, Reporter, TestCase, TestResult } from "@playwright/test/reporter"
import { mkdirSync, writeFileSync } from "node:fs"
import { relative, resolve, sep } from "node:path"

// Deliberately exclude screenshots, traces, call arguments, logs, accounts and failure text.
export default class Evidence implements Reporter {
  private events: [string, string][] = []
  onTestEnd(test: TestCase, result: TestResult) {
    const file = relative(resolve("tests"), test.location.file).split(sep).join("/")
    const key = "web/tests/" + file + "::" + test.title
    const status =
      result.status === "passed" && test.expectedStatus === "passed" && !result.retry
        ? "passed"
        : result.status === "skipped"
          ? "skipped"
          : "failed"
    this.events.push([key, status])
  }
  onEnd(result: FullResult) {
    const run = process.env.PORTFOLD_CHECK_RUN || ""
    const revision = process.env.PORTFOLD_CHECK_REVISION || ""
    if (!/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$/.test(run) || !/^[a-f0-9]{40}$/.test(revision))
      throw new Error("Missing verification run or revision")
    const folder = resolve("../.local/checks", run)
    mkdirSync(folder, { recursive: true })
    const data = {
      version: 1,
      run,
      revision,
      product: "base",
      surface: "browser",
      ok: result.status === "passed",
      tests: this.events,
    }
    writeFileSync(resolve(folder, "browser.json"), JSON.stringify(data) + "\n", { mode: 0o600 })
  }
}
