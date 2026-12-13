// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, field, dialog, save, lookup, colleague, fit, button } from "./support"
import { stationReceipt } from "./railrate"
import { day } from "../src/labels"
import { verification } from "./rail"

test("price an independently released wagon using actual elapsed contract units", async ({
  page: p,
  browser,
  add,
}) => {
  const lead = await colleague(browser, add, "manager")
  try {
    const { setup, unit } = await stationReceipt(p, add, lead)
    await p.goto("/work/rail-tariffs")
    await open(p, "新建站点费率", {
      agreement: "TC" + setup.id,
      start: day(-10),
      end: day(10),
      free: "1",
      step: "720",
      "tiers-0-rate": "10.425",
      ...verification,
    })
    for (const [k, v] of Object.entries({
      direction: "AP",
      service: "holding",
      purpose: "empty",
      equipment: "wagon",
      currency: "EUR",
      method: "elapsed",
    }))
      await field(dialog(p), k).selectOption(v)
    await lookup(p, "station", "A" + setup.id)
    await lookup(p, "operator", setup.carrier.number)
    await lookup(p, "party", setup.owner.number)
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    await lead.goto(p.url())
    await open(lead, "核准站点费率", verification)
    await field(dialog(lead), "decision").selectOption("accept")
    await save(lead)
    await expect(lead.locator("h1 .badge")).toHaveText("生效")
    await lead.setViewportSize({ width: 390, height: 850 })
    await open(lead, "试算在站费用")
    await lookup(lead, "stay", unit)
    await button(dialog(lead), "查看方案").click()
    await expect(dialog(lead)).toContainText("20.85 EUR")
    await expect(dialog(lead).getByRole("table", { name: "分档计算" })).toContainText("10.425")
    await fit(lead)
  } finally {
    await lead.close()
  }
})
