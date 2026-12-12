// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, lookup, save, fit, button, link, dialog, field, unique, fill } from "./support"
import { day } from "../src/labels"

test("assemble two airwaybills, preview cargo labels, search from capacity and reserve space", async ({
  page: p,
  add,
}) => {
  const customer = await add("customers", { name: "Larch " + unique() })
  const lane = { origin: "CNPVG", destination: "DEFRA", mode: "air" }
  const c = await add("consols", {
    ...lane,
    carrier: "Pine Air",
    vessel: "A330",
    voyage: "PN721",
    etd: day(2),
    eta: day(3),
    mbl: "947-12345675",
  })
  for (const suffix of ["A", "B"])
    await add("shipments", {
      ...lane,
      consol: c.id,
      customer: customer.id,
      hbl: "BLC-" + suffix,
      quantity: 1,
      equipment: "LOOSE",
      goods: "Books",
      weight: "100",
      volume: "1.2",
      packages: 4,
      shipper: "J. Lee",
      consignee: "M. Klein",
    })
  await p.goto("/")
  await link(p, "空运中心").click()
  await link(p, "航班与舱位").click()
  await open(p, "登记航班", {
    carrier: "Pine Air",
    aircraft: "A330",
    code: "PN721",
    origin: "PVG",
    destination: "FRA",
    cutoff: day(2) + "T05:00",
    depart: day(2) + "T09:00",
    arrive: day(2) + "T22:30",
    pieces: "10",
    weight: "220",
    volume: "2.4",
    reference: "S-88",
  })
  await save(p, "保存")
  await expect(p.locator("h1")).toContainText("PN721")
  await expect(p.locator(".work-facts")).toContainText("Asia/Shanghai")
  await expect(p.locator(".work-facts")).toContainText("Europe/Berlin")
  await link(p, "航空档案").click()
  await open(p, "建立航空档案")
  await lookup(p, "consol", c.number)
  await fill(dialog(p), {
    origin_agent: "Shanghai",
    destination_agent: "Frankfurt",
    prealert: "EU Alert 97",
    pieces: "8",
    weight: "200",
    volume: "2.4",
  })
  await save(p, "保存")
  await expect(p.locator(".work-board")).toContainText("BLC-A")
  await button(p, "单据与打印").click()
  await expect(p.locator(".work-print")).toContainText("BLC-B")
  await p.getByLabel("选择单据").selectOption({ label: "货物标签 · BLC-A" })
  await expect(p.locator(".work-labels svg[role=img]")).toHaveCount(4)
  await expect(p.locator(".work-labels svg").first().locator("rect").first()).toBeAttached()
  await field(p, "from").fill("3")
  await expect(p.locator(".work-labels section")).toHaveCount(2)
  const bytes = await p.pdf({ format: "A4", printBackground: true })
  expect(bytes.length).toBeGreaterThan(10000)
  await button(p, "返回作业").click()
  for (const key of ["BLC-A", "BLC-B"]) {
    await open(p, "复核运单", { evidence: "Original signed instructions" })
    await field(dialog(p), "house").selectOption({ label: key })
    await save(p)
    await expect(p.locator(".work-block").filter({ hasText: "分单凭据" })).toContainText(key)
  }
  await open(p, "智能选路", { earliest: day(1) + "T09:00", latest: day(3) + "T09:00" })
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText("PN721")
  await button(dialog(p), "核对方案").click()
  await fill(dialog(p), { request_ref: "PN-7788" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待承运确认")
  await open(p, "承运确认", { evidence: "PN-7788 / Confirmed" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已确认")
  await p.setViewportSize({ width: 390, height: 860 })
  await fit(p)
  await p.locator(".work-scroll").getByRole("link", { name: "PN721" }).first().click()
  await expect(p.locator(".work-stats div").first().locator("dd")).toHaveText("2")
  await fit(p)
})
