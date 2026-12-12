// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, field, dialog, open, fill, save, fit, lookup, unique, colleague } from "./support"
import { day } from "../src/labels"

test("compare gate dates before assessment, approve actual days and post a charge", async ({
  page: p,
  add,
  browser,
}) => {
  const token = unique()
  const calName = "C" + token
  await add("work/calendars/0/new", {
    code: calName,
    name: "Shanghai",
    country: "CN",
    zone: "Asia/Shanghai",
    weekdays: "1234567",
    evidence: "Operating schedule",
  })
  const party = await add("customers", { name: "Shore " + token })
  const lane = { origin: "CNSHA", destination: "DEHAM" }
  const vessel = await add("consols", {
    ...lane,
    carrier: "Line",
    voyage: token,
    vessel: "Relay",
    mbl: "D-" + token,
    etd: day(2),
    eta: day(23),
  })
  const job = await add("shipments", {
    ...lane,
    quantity: 1,
    customer: party.id,
    hbl: "D-" + token,
    goods: "Furniture",
    weight: 300,
    volume: 6,
    packages: 6,
    equipment: "LCL",
    ready_on: day(-5),
  })
  const booking = await add("work/ocean-bookings/0/new", {
    consol: vessel.id,
    service_ref: "B-" + token,
    service: "lcl",
    equipment: "20GP",
    max_weight: 4000,
    max_volume: 29,
    shipper: "Shipper",
    consignee: "Receiver",
    terms: "Request",
  })
  const base = booking.link.slice(1)
  const at = (days: number, hour: number) =>
    day(days) + "T" + String(hour).padStart(2, "0") + ":00:00+08:00"
  const attached = await add(
    base + "/attach",
    { items: [{ shipment: job.id }], evidence: "Assign" },
    booking.version,
  )
  const requested = await add(
    base + "/request",
    { at: at(-5, 8), evidence: "Request" },
    attached.version,
  )
  const accepted = await add(
    base + "/reply",
    { at: at(-5, 9), reply: "accept", reference: "R-" + token, evidence: "Line reply" },
    requested.version,
  )
  const unit = await add(
    base + "/unit",
    {
      code: "QHSU6578927",
      tare: 2200,
      gross_limit: 30000,
      cube_limit: 29,
      at: at(-4, 11),
      evidence: "Handover",
    },
    accepted.version,
  )
  await p.goto(unit.link)
  await open(p, "建议分装")
  await button(dialog(p), "查看方案").click()
  await button(dialog(p), "核对方案").click()
  await fill(dialog(p), { at: day(-4) + "T12:00", evidence: "Loader" })
  await save(p)
  await open(p, "完成封装", { at: day(-4) + "T13:00", seal: "S" + token, evidence: "Check" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已封装")
  await p.goto("/work/time-tariffs")
  await open(p, "新建用箱费率", {
    agreement: "Local " + token,
    rule: "DET 1",
    start: day(-100),
    end: day(100),
    location: "CNSHA",
    free: "2",
    "steps-0-rate": "51.25",
    evidence: "Terms",
  })
  await field(dialog(p), "currency").selectOption("USD")
  await field(dialog(p), "kind").selectOption("detention")
  await field(dialog(p), "flow").selectOption("export")
  await lookup(p, "calendar", calName)
  await save(p, "保存")
  await expect(p.locator("h1 .badge")).toHaveText("待复核")
  const manager = await colleague(browser, add, "manager")
  try {
    await manager.goto(p.url())
    await open(manager, "复核费率", { evidence: "Approved original" })
    await field(dialog(manager), "decision").selectOption("active")
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText("已生效")
    await p.goto("/work/container-fees")
    await open(p, "发起用箱核对", {
      price_date: day(-4),
      responsibility: "Shipment terms",
      authority: "Signed rate",
    })
    await lookup(p, "tariff", "Local " + token)
    await lookup(p, "party", party.number)
    await lookup(p, "unit", "QHSU6578927")
    await field(dialog(p), "side").selectOption("AP")
    await field(dialog(p), "regime").selectOption("contract")
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("跟踪中")
    const file = p.url()
    await open(p, "比较与送审", { delay: "5" })
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("+256.25 USD")
    await expect(button(dialog(p), "核对方案")).toHaveCount(0)
    await p.goto(unit.link)
    await open(p, "登记核实总重", {
      kg: "2500",
      measured: day(-4) + "T14:00",
      signed_by: "Reviewer",
      provider: "Provider",
      authorization: "Terms",
      evidence: "Verified",
    })
    await field(dialog(p), "method").selectOption("sum")
    await save(p)
    await open(p, "核对总重回执", {
      carrier_ref: "C",
      terminal_ref: "T",
      carrier_at: day(-4) + "T15:00",
      terminal_at: day(-4) + "T16:00",
    })
    await save(p)
    await open(p, "登记进场", { station: "CY", at: day(-1) + "T10:00", evidence: "Gate receipt" })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已进场")
    await p.goto(file)
    await open(p, "比较与送审")
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("102.50 USD")
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), { evidence: "Gate confirmed" })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待核定")
    await manager.goto(file)
    await open(manager, "核定费用", { evidence: "Agreed" })
    await field(dialog(manager), "decision").selectOption("approved")
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText("可入账")
    await p.reload()
    await open(p, "登记账单与分摊", {
      invoice: "AP-" + token,
      issued: day(),
      due: day(14),
      evidence: "Original",
    })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已计费")
    await p.setViewportSize({ width: 390, height: 844 })
    await fit(p)
    await p.locator('.work-block a[href^="/charges/"]').first().click()
    await expect(p.locator("main")).toContainText("102.50")
    await expect(button(p, "作废")).toHaveCount(0)
    await p.getByRole("link", { name: /来源单据/ }).click()
    await expect(p).toHaveURL(file)
  } finally {
    await manager.close()
  }
})
