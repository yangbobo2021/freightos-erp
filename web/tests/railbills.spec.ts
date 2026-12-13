// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { readFileSync } from "node:fs"
import { test, open, field, dialog, save, lookup, colleague, fit, button, fill } from "./support"
import { stationReceipt } from "./railrate"
import { day } from "../src/labels"
import { verification } from "./rail"

test("post rail equipment costs, export each debit and dispute against the original", async ({
  page: p,
  browser,
  add,
}) => {
  const lead = await colleague(browser, add, "manager")
  try {
    const { setup, unit } = await stationReceipt(p, add, lead)
    const rate = await add("work/rail-tariffs/0/new", {
      agreement: "TC" + setup.id,
      start: day(-10),
      end: day(10),
      free: 1,
      step: 720,
      tiers: [{ rate: "10.425" }],
      direction: "AP",
      service: "holding",
      purpose: "empty",
      equipment: "wagon",
      currency: "EUR",
      method: "elapsed",
      party: setup.owner.id,
      station: setup.start.id,
      operator: setup.carrier.id,
      ...verification,
    })
    await setup.accept(rate)
    await p.goto("/work/rail-settlements")
    await open(p, "核对铁路账期", { start: day(-9), end: day(-1) })
    await lookup(p, "tariff", rate.number)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("EUR 20.85")
    await expect(dialog(p).getByRole("table", { name: "逐车箱计费" })).toContainText(unit)
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), { authority: "Hire terms", ...verification })
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    const bill = p.url()
    await lead.goto(bill)
    await open(lead, "核准铁路结算", verification)
    await field(dialog(lead), "decision").selectOption("accept")
    await save(lead)
    await p.reload()
    await open(p, "登记铁路账单", {
      invoice: "B" + setup.id,
      amount: "20.85",
      due: day(5),
      ...verification,
    })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已开账")
    const pending = p.waitForEvent("download")
    await p.getByText("逐车核对文件", { exact: true }).click()
    const data = JSON.parse(readFileSync(await (await pending).path(), "utf8"))
    expect(data.facts.items[0].clock.debits).toBe(2)
    expect(data.facts.items[0].events.wagon).toBe(unit)
    await open(p, "提出铁路费用异议", { reference: "D" + setup.id, ...verification })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("异议中")
    await p.locator('.work-block a[href^="/charges/"]').first().click()
    await expect(button(p, "登记付款")).toHaveCount(0)
    await lead.goto(bill)
    await lead.setViewportSize({ width: 390, height: 840 })
    await open(lead, "处理铁路异议", verification)
    await field(dialog(lead), "decision").selectOption("uphold")
    await save(lead)
    await expect(lead.locator("h1 .badge")).toHaveText("已开账")
    await fit(lead)
  } finally {
    await lead.close()
  }
})
