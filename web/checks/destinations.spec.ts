// SPDX-FileCopyrightText: 2026 yangbobo2021
import { appendFileSync } from "node:fs"
import { expect, type Page } from "@playwright/test"
import { test } from "../tests/support"
import type { Place } from "../src/destinations"

async function visit(p: Page, entry: Place) {
  const failures: string[] = []
  const responses: string[] = []
  const record = (error: Error) => failures.push(error.message.slice(0, 550))
  p.on("pageerror", record)
  const observed = (r: import("@playwright/test").Response) => {
    const path = new URL(r.url()).pathname
    if (!path.startsWith("/api/")) return
    responses.push(path)
    if (!r.ok() && r.status() !== 304) failures.push(path + " " + r.status())
  }
  p.on("response", observed)
  const result = { key: entry.key, path: entry.path, heading: "", failures, responses }
  try {
    const [status, overview] = await Promise.all([
      p.goto(entry.path),
      p.waitForResponse((r) => new URL(r.url()).pathname === "/api/overview/", { timeout: 30000 }),
    ])
    expect(overview.ok()).toBe(true)
    expect(status?.ok()).toBe(true)
    const main = p.locator("main")
    await expect(main).toBeVisible()
    await expect(main).toContainText(/\S/)
    await expect(main.locator('.status-box[role="status"]')).toHaveCount(0, { timeout: 20000 })
    const requested = new URL(entry.path, p.url())
    const actual = new URL(p.url())
    expect(actual.pathname).toBe(requested.pathname)
    for (const [key, value] of requested.searchParams)
      expect(actual.searchParams.get(key), key).toBe(value)
    if (entry.key.startsWith("work.")) {
      await expect(main.locator(".work-board h1")).toContainText(entry.name[0])
    }
    for (const [key, label] of [
      ["stage", "询价阶段"],
      ["report", "选择报表"],
      ["metric", "分析指标"],
    ]) {
      const value = requested.searchParams.get(key)
      if (value) await expect(main.locator('select[aria-label="' + label + '"]')).toHaveValue(value)
    }
    result.heading = (
      (await main.locator("h1").allTextContents()).join(" · ") || (await main.innerText())
    ).slice(0, 90)
    expect(result.heading.trim().length).toBeGreaterThan(0)
    await expect(main.getByRole("button", { name: "重试", exact: true })).toHaveCount(0)
  } catch (error) {
    record(error as Error)
  } finally {
    p.off("pageerror", record)
    p.off("response", observed)
  }
  return result
}

test("render every authorised destination with its actual API and declared parameters", async ({
  page,
  add,
}, info) => {
  expect(add).toBeDefined()
  const profile = await (await page.request.get("/api/session/")).json()
  const office = profile.workspaces[0]
  expect(office.role).toBe("admin")
  const result = await page.request.get("/api/views/destinations/", {
    headers: { "X-Workspace": String(office.id) },
  })
  expect(result.ok()).toBe(true)
  const places: Place[] = await result.json()
  expect(places.some((v) => v.key === "rfqs")).toBe(true)
  const queue = places.filter(
    (v) => !process.env.PORTFOLD_CENSUS_PREFIX || v.key.startsWith(process.env.PORTFOLD_CENSUS_PREFIX),
  )
  expect(queue.length).toBeGreaterThan(0)
  const total = queue.length
  const file = info.outputPath("views.jsonl")
  const broken: string[] = []
  let n = 0
  async function run(p: Page) {
    let v
    while ((v = queue.shift())) {
      const record = await visit(p, v)
      appendFileSync(file, JSON.stringify(record) + "\n")
      n++
      if (record.failures.length) {
        broken.push(v.key)
        console.error(
          v.key,
          record.failures.map((r) => r.split("\n")[0]),
        )
      }
      if (n % 50 === 0 || n === total) console.log(n + "/" + total, "visited", broken.length, "failed")
    }
  }
  await Promise.all([run(page), run(await page.context().newPage())])
  expect(n).toBe(total)
  expect(broken).toEqual([])
})
