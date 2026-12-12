// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, open, field, save, button, dialog, fit, colleague, peerAccess } from "./support"
import { garage } from "./road"

test("check road carrier scope and hold equipment until independent release", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  try {
    const { asset, id } = await garage(add, await peerAccess(manager))
    await p.goto(asset.link)
    await expect(p.locator("h1")).toContainText("RG" + id)
    await open(p, "查可用范围", { start: day(1) + "T09:00", end: day(1) + "T19:00", km: "5001" })
    await field(dialog(p), "countries-0-country").selectOption("GB")
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("触及保养里程")
    await button(dialog(p), "关闭").last().click()
    await open(p, "故障停用", {
      at: day(-1) + "T18:00",
      topic: "Inspection required",
      responsible: "Depot",
      evidence: "Report",
    })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("停用中")
    await open(p, "提交完工记录", {
      at: day(-1) + "T20:00",
      km: "50010",
      inspect_by: day(90),
      service_km: "56000",
      details: "Verified work",
      evidence: "Signed",
    })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待验收")
    await manager.goto(p.url())
    await open(manager, "独立验收", { evidence: "Second review" })
    await field(dialog(manager), "decision").selectOption("release")
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText("已验收")
    await p.setViewportSize({ width: 390, height: 844 })
    await p.goto(asset.link)
    await expect(p.locator("main")).toContainText("56000")
    await fit(p)
  } finally {
    await manager.close()
  }
})
