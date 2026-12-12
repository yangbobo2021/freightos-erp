// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { button, colleague, dialog, field, fill, fit, lookup, open, save, test, unique } from "./support"

test("review an alias from an uploaded list with a second person", async ({ page: p, browser, add }) => {
  const key = unique()
  const customer = await add("customers", { name: "Port customer " + key })
  const shipper = "Shipper " + key
  const job = await add("shipments", {
    customer: customer.id,
    mode: "road",
    direction: "transit",
    origin: "CHGVA",
    destination: "FRPAR",
    equipment: "LTL",
    quantity: 1,
    goods: "Cloth",
    shipper,
    consignee: "Recipient " + key,
  })
  const manager = await colleague(browser, add, "manager")
  async function approve(url: string, title = "复核启用") {
    await manager.goto(url)
    await open(manager, title, { evidence: "External source checked" })
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText(title === "复核启用" ? "在用" : "已复核")
  }
  try {
    await p.goto("/work/screening-lists")
    await open(p, "导入授权名单", {
      code: key,
      edition: "2026-" + key,
      publisher: "Training authority",
      as_of: day(-1),
      review_by: day(10),
      evidence: "Supplied",
    })
    const content =
      "agency,id,name,aliases,addresses,programs,reference\nSource,1,North Testing," +
      shipper +
      ",Quay,Internal,Dossier\n"
    await field(dialog(p), "data").setInputFiles({
      name: "list.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(content),
    })
    await expect(field(dialog(p), "data-text")).toHaveValue(content)
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待审")
    const list = p.url()
    const id = Number(list.split("/").pop())
    await approve(list)
    const rule = await add("work/trade-controls/0/new", {
      code: "RUN-" + key,
      name: "Trade review",
      jurisdiction: "FR",
      mode: "road",
      destination: "FR",
      measure: "screen",
      sources: [{ release: id }],
      through: day(6),
      evidence: "Route policy",
    })
    await approve(rule.link)
    await p.goto("/work/screenings")
    await open(p, "查找核验依据")
    await lookup(p, "shipment", job.number)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("North Testing")
    await expect(dialog(p)).toContainText("别名")
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), { evidence: "Counterparties checked" })
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待调查")
    await open(p, "调查候选", { evidence: "Entity documents confirm different registrant" })
    await field(dialog(p), "match").selectOption({ index: 1 })
    await field(dialog(p), "finding").selectOption("different")
    await save(p)
    await expect(p.locator("main")).toContainText("排除匹配")
    await open(p, "提交贸易复核", { evidence: "Ownership and scope checked" })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    await approve(p.url(), "独立复核")
    await manager.setViewportSize({ width: 390, height: 844 })
    await fit(manager)
  } finally {
    await manager.close()
  }
})
