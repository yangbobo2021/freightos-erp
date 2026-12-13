// SPDX-FileCopyrightText: 2026 yangbobo2021
import { readFileSync } from "node:fs"
import { expect } from "@playwright/test"
import { test, button, open, dialog, field, fill, save, fit, colleague, unique } from "./support"
import { day } from "../src/labels"
import { hour } from "./river"

test("prepare an English customer notice from a job and record delivery and acknowledgment separately", async ({
  page: p,
  browser,
  add,
}) => {
  const id = unique()
  const customer = await add("customers", {
    name: "West Dock " + id,
    email: "desk@example.org",
    locale: "en-GB",
  })
  const lane = { origin: "CNSHA", destination: "DEHAM", direction: "export" }
  const master = await add("consols", {
    ...lane,
    mbl: "PRIVATEMASTER" + id,
    carrier: "Line",
    voyage: id,
    vessel: "Alba",
    etd: day(2),
    eta: day(19),
  })
  const j = await add("shipments", {
    ...lane,
    hbl: "HOUSE" + id,
    consol: master.id,
    booking: "INTERNAL-" + id,
    customer: customer.id,
    goods: "Chairs",
    equipment: "LCL",
    quantity: 1,
    packages: 8,
    weight: 210,
    ready_on: day(-1),
    notes: "INTERNAL COSTS",
  })
  await add(
    "shipments/" + j.id + "/advance",
    { stage: "booked", occurred_on: day(), evidence: "Signed confirmation" },
    j.version,
  )
  const peer = await colleague(browser, add, "service")
  try {
    const path = "/shipments/" + j.id
    await p.goto(path)
    await button(p.locator(".job-tabs"), "通知").click()
    await open(p, "拟写通知", { instruction: "客户要订舱确认，内部记录不可转发" })
    await button(dialog(p), "查看方案").click()
    const suggested = p.locator(".work-choice").first()
    await expect(suggested).toContainText("订舱确认")
    await expect(suggested).toContainText("Booking confirmation")
    await expect(suggested).not.toContainText("PRIVATEMASTER")
    await button(suggested, "核对方案").click()
    await fill(dialog(p), {
      authority: "Buyer-approved address",
      addition: "Please confirm the booking.",
      due: day(1),
    })
    await field(dialog(p), "reply").check()
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    await expect(button(p, "下载邮件草稿")).toHaveCount(0)
    await peer.goto(p.url())
    await expect(peer.locator(".work-board")).toContainText("HOUSE" + id)
    await open(peer, "独立复核通知", {
      evidence: "Confirmed against current booking and client mandate",
    })
    await field(dialog(peer), "decision").selectOption("approve")
    await save(peer)
    await p.reload()
    const downloading = p.waitForEvent("download")
    await button(p, "下载邮件草稿").click()
    const file = await downloading
    expect(file.suggestedFilename()).toMatch(/-v1\.eml$/)
    const raw = readFileSync(await file.path(), "utf-8")
    expect(raw).toContain("To: desk@example.org")
    expect(raw).not.toContain("INTERNAL")
    expect(raw).not.toContain("PRIVATEMASTER")
    await expect(p.locator("h1 .badge")).toHaveText("已核准")
    await open(p, "登记通知发出", {
      at: hour(8),
      reference: "Mail" + id,
      evidence: "Sent folder receipt",
    })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("等待回执")
    await open(p, "核对通知回执", { at: hour(8), evidence: "Acknowledged by customer" })
    await field(dialog(p), "kind").selectOption("confirm")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已收妥")
    await p.setViewportSize({ width: 375, height: 740 })
    await fit(p)
    await p.goto(path + "?tab=notices")
    await expect(p.locator(".carriage-list")).toContainText("Mail" + id)
    await fit(p)
  } finally {
    await peer.close()
  }
})
