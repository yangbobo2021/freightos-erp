// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { colleague, button, dialog, field, fill, fit, lookup, open, save, test, unique } from "./support"

test("build a published rotation and confirm an optimized reefer request", async ({
  page: p,
  add,
  browser,
}) => {
  const key = unique()
  const principal = await add("customers", { name: "Ocean partner " + key })
  const customer = await add("customers", { name: "Fruit " + key })
  await p.goto("/work/liner-voyages")
  await open(p, "编制航次", {
    line: "Ocean " + key,
    schedule: "Asia",
    vessel: "Lark",
    registry: "REG" + key,
    voyage: "N" + key,
    teu: "25",
    kg: "290000",
    cube: "2000",
    plugs: "2",
    evidence: "Carrier advice",
    "calls-0-port": "CNSHA",
    "calls-0-terminal": "Pier 5",
    "calls-0-eta": day(1) + "T10:00",
    "calls-0-etd": day(1) + "T20:00",
    "calls-1-port": "SGSIN",
    "calls-1-terminal": "Pier 1",
    "calls-1-eta": day(6) + "T11:00",
    "calls-1-etd": day(6) + "T16:00",
  })
  for (const name of ["principal", "calls-0-agent", "calls-1-agent"])
    await lookup(p, name, principal.number)
  await field(dialog(p), "calls-0-zone").selectOption("Asia/Shanghai")
  await field(dialog(p), "calls-1-zone").selectOption("Asia/Singapore")
  await save(p, "保存")
  await expect(p.locator("h1 .badge")).toHaveText("编制中")
  await open(p, "发布班期", { evidence: "Authorization" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已发布")
  const voyage = p.url()
  await open(p, "登记舱位申请", {
    source: key,
    ready: day() + "T08:00",
    quantity: "1",
    kg: "20000",
    cube: "40",
    teu: "2",
    plugs: "1",
    goods: "Fruit",
    special: "Cold carriage approval",
    evidence: "Shipper instruction",
  })
  await lookup(p, "customer", customer.number)
  await field(dialog(p), "origin").selectOption({ index: 1 })
  await field(dialog(p), "destination").selectOption({ index: 2 })
  await field(dialog(p), "kind").selectOption("box")
  await field(dialog(p), "equipment").selectOption("40RF")
  await field(dialog(p), "category").selectOption("cold")
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("候补")
  const lot = p.url()
  await p.goto(voyage)
  await open(p, "比选候补组合")
  await button(dialog(p), "查看方案").click()
  await expect(dialog(p)).toContainText("全部组合比选")
  await button(dialog(p), "核对方案").click()
  await fill(dialog(p), { "items-0-reference": "CF-" + key, evidence: "Carrier accepted" })
  await save(p)
  await expect(p.locator(".work-block").filter({ hasText: "接单与运输" })).toContainText("CF-" + key)
  await p.setViewportSize({ width: 390, height: 850 })
  await fit(p)
  await p.goto(lot)
  await expect(p.locator("h1 .badge")).toHaveText("已接单")
  await fit(p)
  await open(p, "核对货物标识", { bill: "BL-" + key, codes: "CSQU3054383", evidence: "Box tally" })
  await save(p)
  await expect(p.locator("main")).toContainText("CSQU3054383")
  await p.goto(voyage)
  await p.locator('a[href^="/work/port-calls/"]').first().click()
  await expect(p.locator("h1 .badge")).toHaveText("待到港")
  const port = p.url()
  await open(p, "核对进出港舱单")
  await field(dialog(p), "flow").selectOption("departure")
  await button(dialog(p), "查看方案").click()
  await expect(dialog(p)).toContainText("CSQU3054383")
  await button(dialog(p), "核对方案").click()
  await fill(dialog(p), { authority: "Port Authority", evidence: "Reviewed" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待复核")
  const manager = await colleague(browser, add, "manager")
  try {
    await manager.goto(p.url())
    await open(manager, "复核港口舱单", { evidence: "Tally verified" })
    await field(dialog(manager), "decision").selectOption("approved")
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText("待报送")
  } finally {
    await manager.close()
  }
  await p.reload()
  await open(p, "登记实际报送", { at: day(-1) + "T14:00", reference: "F-" + key, evidence: "Filed" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待回执")
  await open(p, "登记舱单回执", { at: day(-1) + "T15:00", reference: "R-" + key, evidence: "Receipt" })
  await field(dialog(p), "decision").selectOption("accepted")
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已接受")
  await fit(p)
  await p.goto(port)
  await expect(p.locator("main")).toContainText("R-" + key)
  await fit(p)
})
