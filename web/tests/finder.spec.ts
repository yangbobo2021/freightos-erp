// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, unique, button, dialog, fit, colleague } from "./support"
import { day } from "../src/labels"

test("look up a spaced air master, refine results and open the selected source by keyboard", async ({
  page: p,
  add,
}) => {
  const name = "Spring Air " + unique()
  const client = await add("customers", { name })
  const lane = { origin: "CNPVG", destination: "DEFRA", mode: "air" }
  const data = await add("consols", {
    ...lane,
    carrier: name,
    vessel: "B777",
    voyage: "K610",
    mbl: "325-00000011",
    etd: day(2),
    eta: day(3),
  })
  const house = "SP-" + unique()
  const job = await add("shipments", {
    ...lane,
    consol: data.id,
    customer: client.id,
    hbl: house,
    quantity: 1,
    equipment: "LOOSE",
    weight: "12.4",
    volume: "0.25",
    packages: 6,
    goods: "Books",
    shipper: "Shanghai export",
    consignee: "Transit GmbH",
  })
  const file = await add("work/air-files/0/new", {
    consol: data.id,
    origin_agent: "Shanghai export",
    destination_agent: "Transit GmbH",
    prealert: "EU-4",
    pieces: 6,
    weight: "12.4",
    volume: "0.25",
  })
  await p.goto("/")
  await button(p, "全局搜索").click()
  const box = dialog(p).getByRole("combobox")
  await box.fill("325 00000011")
  const hits = dialog(p).getByRole("option")
  await expect(hits).toHaveCount(4)
  await expect(hits.first()).toContainText("主单号")
  await expect(hits.filter({ hasText: "航空档案" })).toHaveAttribute("href", file.link)
  await button(dialog(p), "业务资料").click()
  await expect(dialog(p)).toContainText("没有匹配结果")
  await button(dialog(p), "运输").click()
  await expect(hits).toHaveCount(4)
  await box.fill(house)
  await box.press("Enter")
  await expect(hits).toHaveCount(2)
  await expect(hits.first()).toHaveAttribute("href", "/shipments/" + job.id)
  await box.press("ArrowDown")
  await expect(hits.nth(1)).toHaveAttribute("aria-selected", "true")
  await box.press("Enter")
  await expect(p).toHaveURL(new RegExp(file.link + "$"))
  await expect(p.locator(".work-board")).toContainText(house)
  await p.setViewportSize({ width: 375, height: 740 })
  await p.keyboard.press("Control+k")
  await box.fill(name)
  await expect(hits.filter({ hasText: data.number }).first()).toBeVisible()
  await fit(p)
  await expect
    .poll(() => dialog(p).evaluate((x) => x.scrollWidth - x.clientWidth))
    .toBeLessThanOrEqual(1)
  await box.press("Escape")
  await expect(dialog(p)).toHaveCount(0)
})

test("Jump to air booking work and the selected unbilled revenue measure in either language", async ({
  page: p,
  add,
}) => {
  expect(add).toBeDefined()
  const recordQueries: string[] = []
  p.on("request", (r) => {
    if (new URL(r.url()).pathname === "/api/search/") recordQueries.push(r.url())
  })
  await p.goto("/")
  await button(p, "全局搜索").click()
  const box = dialog(p).getByRole("combobox")
  await box.fill("> 空运订舱")
  const hit = (path: string) => dialog(p).locator(`[role=option][href="${path}"]`)
  await expect(hit("/work/air-bookings")).toContainText("订舱与交接")
  await expect(hit("/analytics?report=air")).toContainText("报表")
  await hit("/work/air-bookings").click()
  await expect(p).toHaveURL(/\/work\/air-bookings$/)
  await expect(p.locator(".work-board h1")).toContainText("订舱与交接")
  await p.keyboard.press("Control+k")
  await button(dialog(p), "找功能").click()
  await box.fill("Unbilled revenue")
  const route = "/analytics?report=profit&metric=estimated_revenue"
  await expect(hit(route)).toContainText("待开净收入")
  await expect(hit(route)).toContainText("业务毛利")
  await expect(hit(route)).toHaveAttribute("aria-selected", "true")
  await box.press("Enter")
  await expect(p).toHaveURL(route)
  await expect(p.getByLabel("分析指标")).toHaveValue("estimated_revenue")
  await p.locator(".lang").click()
  await button(p, "Search").click()
  await box.fill("＞待开净收入")
  await expect(hit(route)).toContainText("Unbilled revenue")
  await box.fill("业务账单")
  await expect(hit("/bills")).toContainText("Bills")
  await box.press("Enter")
  await expect(p.locator("h1")).toHaveText("Freight bills")
  expect(recordQueries).toEqual([])
})

test("Keep the workflow index scoped to the current role and enabled businesses on mobile", async ({
  page: p,
  browser,
  add,
}) => {
  const peer = await colleague(browser, add, "ops")
  try {
    await peer.setViewportSize({ width: 375, height: 700 })
    await peer.goto("/")
    await button(peer, "全局搜索").click()
    const d = dialog(peer),
      box = d.getByRole("combobox")
    await button(d, "找功能").click()
    const items = d.getByRole("option")
    await expect(items.first()).toBeVisible()
    await expect(button(d, "上一页")).toBeDisabled()
    await button(d, "下一页").click()
    await expect(button(d, "上一页")).toBeEnabled()
    await fit(peer)
    for (const query of [
      "循环盘点",
      "待开净收入",
      "Unbilled revenue",
      "应收账单",
      "智能承运分配",
      "供应商对账",
    ]) {
      await box.fill(query)
      await expect(d).toContainText("没有匹配的功能")
      await expect(items).toHaveCount(0)
      await box.press("Enter")
      await expect(d).toBeVisible()
    }
    await box.fill("Air bookings")
    await expect(d.locator('[href="/performance?report=air"]')).toContainText("空运订舱")
    await expect(d.locator('[href^="/analytics"]')).toHaveCount(0)
    await d.locator('[href="/performance?report=air"]').click()
    await expect(peer).toHaveURL("/performance?report=air")
    await expect(peer.locator(".trend")).toBeVisible()
    await fit(peer)
  } finally {
    await peer.close()
  }
  await p.goto("/")
  await button(p, "全局搜索").click()
  await dialog(p).getByRole("combobox").fill(">Cycle counts")
  await expect(dialog(p)).toContainText("没有匹配的功能")
})

test("Clear the previous search when the work directory fails and retry on the same query", async ({
  page: p,
  add,
}) => {
  const name = "Still pending " + unique()
  await add("customers", { name })
  await p.goto("/")
  await button(p, "全局搜索").click()
  const d = dialog(p),
    box = d.getByRole("combobox")
  await box.fill(name)
  await expect(d.getByRole("option").first()).toContainText(name)
  await p.route("**/api/views/destinations/", (route) => route.abort("failed"), { times: 1 })
  await button(d, "找功能").click()
  await box.press("Enter")
  await expect(d.getByRole("option")).toHaveCount(0)
  await expect(d).toContainText("无法获取业务视图目录")
  await box.fill("FCL")
  await button(d, "重试").click()
  await expect(d.locator('[href="/work/ocean-bookings"]')).toContainText("海运订舱")
  await button(d, "业务资料").click()
  await box.press("Enter")
  await expect(p).toHaveURL("/")
  await box.fill(name)
  await expect(d.getByRole("option").first()).toContainText(name)
  await box.press("Enter")
  await expect(p).toHaveURL(/\/customers\/\d+$/)
})

test("Accept shortcut typing immediately and preserve the underlying scrolled list after Escape", async ({
  page: p,
  add,
}) => {
  const stem = "Cutover " + unique()
  for (let i = 0; i < 10; i++) await add("customers", { name: stem + " " + i })
  await p.setViewportSize({ width: 1190, height: 502 })
  await p.goto("/customers")
  const field = p.getByLabel("搜索客户管理")
  await field.fill(stem)
  await expect(p.locator(".records tbody tr")).toHaveCount(10)
  const y = await p.evaluate(() => {
    window.scrollTo(0, 96)
    return window.scrollY
  })
  expect(y).toBeGreaterThan(0)
  await expect(field).toBeFocused()
  await p.keyboard.press("Control+k")
  const box = dialog(p).getByRole("combobox")
  await expect(box).toBeFocused()
  await p.keyboard.insertText(">ULD")
  await expect(dialog(p).getByRole("option").first()).toContainText("集装器")
  await expect.poll(() => p.evaluate(() => window.scrollY)).toBe(y)
  await p.keyboard.press("Escape")
  await expect(field).toBeFocused()
  await expect(field).toHaveValue(stem)
  await expect.poll(() => p.evaluate(() => window.scrollY)).toBe(y)
  await p.evaluate(() => window.scrollTo(0, 0))
  const trigger = button(p, "全局搜索")
  await trigger.click()
  await expect(box).toBeFocused()
  await p.keyboard.press("Escape")
  await expect(trigger).toBeFocused()
  expect(await p.evaluate(() => window.scrollY)).toBe(0)
})
