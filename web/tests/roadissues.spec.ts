// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, colleague, field, fit, save, dialog, open, fill, button } from "./support"
import { tripFixture, startTrip } from "./trips"
import { fileEvidence, inMinutes } from "./road"

test("a driver holds a partial pickup until independent approval of the balance", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  const mobile = await colleague(browser, add, "driver")
  try {
    const f = await tripFixture(p, add, manager, mobile)
    const { url, item, id } = f
    const step = await startTrip(f)
    const site = "A" + id
    const pick = { sequence: 1, site }
    await step("arrive", -105, { ...pick, km: 50000 })
    await step("work", -100, pick)
    await step("handover", -95, {
      ...pick,
      order: item.number,
      pieces: 3,
      reference: "PART",
      witness: "Ian Lee",
    })
    await mobile.setViewportSize({ width: 375, height: 800 })
    await mobile.goto(url)
    await open(mobile, "报告交接异常", {
      at: inMinutes(-92).slice(0, 16),
      site,
      evidence: "3 books present per gate count",
    })
    await dialog(mobile).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await field(dialog(mobile), "kind").selectOption("short")
    await save(mobile)
    await expect(mobile.locator("h1 .badge")).toHaveText("需处理")
    await expect(button(mobile, "确认离场")).toHaveCount(0)
    await fit(mobile)
    await manager.goto(url)
    await manager.getByRole("table", { name: "异常记录" }).getByRole("link").click()
    await open(manager, "比较恢复方案", { at: inMinutes(-87).slice(0, 16) })
    await dialog(manager).getByLabel("实际决策时间 · 时区").selectOption("+00:00")
    await button(dialog(manager), "查看方案").click()
    await expect(dialog(manager)).toContainText("涉及 1 件")
    await button(dialog(manager), "核对方案").click()
    await fill(dialog(manager), fileEvidence)
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText("已决定")
    await mobile.reload()
    await expect(button(mobile, "确认离场")).toBeVisible()
    await expect(mobile.getByRole("table", { name: "异常记录" })).toContainText("确认差额")
    await fit(mobile)
  } finally {
    await mobile.close()
    await manager.close()
  }
})
