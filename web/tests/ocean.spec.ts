// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, field, dialog, open, fill, save, fit, lookup, unique } from "./support"
import { day } from "../src/labels"

test("combine two shipments for co-loading and record a carrier reply before booking", async ({
  page: p,
  add,
}) => {
  const token = unique()
  const customer = await add("customers", { name: "Harbor " + token })
  const partner = await add("customers", { name: "Horizon " + token })
  const lane = { origin: "CNSHA", destination: "DEHAM" }
  const vessel = await add("consols", {
    ...lane,
    mbl: "T-" + token,
    vessel: "Beacon " + token,
    voyage: token,
    carrier: "Port " + token,
    etd: day(3),
    eta: day(12),
    cutoff: day(1),
  })
  for (const n of [4, 6]) {
    await add("shipments", {
      ...lane,
      quantity: 1,
      hbl: "H-" + token + n,
      customer: customer.id,
      goods: "Lights",
      packages: n,
      weight: 50 * n,
      volume: n,
      equipment: "LCL",
      ready_on: day(),
      consignee: "Receiver",
      shipper: "Sending",
    })
  }
  await p.goto("/work/ocean-bookings")
  await open(p, "新建海运订舱", {
    service_ref: "S" + token,
    max_weight: "1000",
    max_volume: "10",
    shipper: "A",
    consignee: "B",
    terms: "Request",
  })
  await lookup(p, "consol", vessel.number)
  await field(dialog(p), "relation").selectOption("outbound")
  await field(dialog(p), "service").selectOption("lcl")
  await lookup(p, "partner", partner.number)
  await lookup(p, "customer", customer.number)
  await save(p, "保存")
  await open(p, "智能预配")
  await button(dialog(p), "查看方案").click()
  await expect(dialog(p)).toContainText("500 kg")
  await button(dialog(p), "核对方案").first().click()
  await expect(field(dialog(p), "items-1-shipment")).toBeVisible()
  await fill(dialog(p), { evidence: "Consolidation order" })
  await save(p)
  await expect(p.locator(".work-block").filter({ hasText: "拟订舱清单" })).toContainText("Lights")
  await open(p, "登记订舱申请", { at: day(-1) + "T10:00", evidence: "Request receipt" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待回执")
  const booking = p.url()
  await p.goto("/studio")
  await p
    .getByRole("button", { name: /核对订舱回执/ })
    .first()
    .click()
  await expect(p).toHaveURL(booking)
  await open(p, "登记订舱回执", {
    reference: "BK" + token,
    at: day(-1) + "T12:00",
    evidence: "Accepted",
  })
  await field(dialog(p), "reply").selectOption("accept")
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已确认")
  await p.locator(".work-block").filter({ hasText: "拟订舱清单" }).getByRole("link").first().click()
  await expect(p.locator(".affiliated")).toContainText("海运订舱")
  await expect(p.locator("main")).toContainText("BK" + token)
  await fit(p)
})
