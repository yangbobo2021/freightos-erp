// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, field, link, unique, fit, dialog, open, save } from "./support"
import { day } from "../src/labels"

test("trace a first reply through the forward book and verify it resolves existing work", async ({
  page: p,
  add,
}) => {
  const token = unique(),
    carrier = "Pacific Lane " + token
  const customer = await add("customers", { name: "Forward book " + token })
  const common = { origin: "CNSHA", destination: "DEHAM" }
  async function request(seq: string, days: number) {
    const code = token + seq
    const vessel = await add("consols", {
      ...common,
      carrier,
      vessel: "Brook",
      voyage: code,
      etd: day(3),
      eta: day(24),
      cutoff: day(1),
      mbl: "M-" + code,
    })
    const shipment = await add("shipments", {
      ...common,
      customer: customer.id,
      shipper: "Shipper",
      consignee: "Office",
      goods: "Lamps",
      quantity: 1,
      equipment: "20GP",
      weight: "300",
      volume: 6,
      packages: 6,
      hbl: "H-" + code,
      ready_on: day(-7),
    })
    const booking = await add("work/ocean-bookings/0/new", {
      consol: vessel.id,
      service_ref: "Line-" + code,
      service: "fcl",
      equipment: "20GP",
      max_weight: "1000",
      max_volume: "20",
      shipper: "Shipper",
      consignee: "Office",
      terms: "Order",
    })
    const path = booking.link.slice(1)
    const attached = await add(
      path + "/attach",
      { items: [{ shipment: shipment.id }], evidence: "Assigned" },
      booking.version,
    )
    return add(
      path + "/request",
      { at: day(days) + "T08:00:00+08:00", evidence: "EDI receipt", via: "exchange" },
      attached.version,
    )
  }
  const first = await request("A", -6)
  await add(
    first.link.slice(1) + "/reply",
    {
      at: day(-6) + "T13:00:00+08:00",
      evidence: "Booking accepted",
      reply: "accept",
      reference: "BA-" + token,
    },
    first.version,
  )
  const current = await request("B", -2)
  const report =
    "/analytics?report=forward&metric=watch&include=positive&group=attention&q=" + current.number
  await p.goto(report)
  const list = p.locator(".mt-records")
  await expect(list).toContainText(current.number)
  await expect(list).not.toContainText("Priority follow-up")
  await link(list, "历史与跟进").click()
  const review = p.locator(".bk-desk")
  await expect(review).toContainText("临近截点")
  const pinned = p.url()
  expect(pinned).toContain("signature=")
  await expect(review).toContainText("首次接受率")
  await expect(review).toContainText("100.00%")
  await expect(review).toContainText("5.00 h")
  await expect(review).toContainText("少于 10 份")
  await expect(review.locator(".bk-work")).toHaveCount(1)
  await expect(link(review, first.number)).toHaveAttribute("href", first.link)
  await link(p, "返回列表").click()
  await expect(p).toHaveURL(report)
  await link(list, "历史与跟进").click()
  await link(p, "查看原订舱").click()
  await open(p, "登记订舱回执", {
    reference: "BA2-" + token,
    at: day(-1) + "T12:00",
    evidence: "Verified response",
  })
  await field(dialog(p), "reply").selectOption("accept")
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已确认")
  await link(p, "历史与跟进").click()
  await expect(review).toContainText("按计划跟进")
  await expect(review.locator(".bk-work")).toHaveCount(0)
  await p.goto(pinned)
  await expect(p.locator("main")).toContainText("历史样本已变")
  await button(p, "读取最新记录").click()
  await expect(review).toContainText("按计划跟进")
  await p.setViewportSize({ width: 375, height: 780 })
  await fit(p)
  expect(
    await review.locator(".table-wrap").evaluate((el) => el.scrollWidth - el.clientWidth),
  ).toBeLessThanOrEqual(1)
  await link(p, first.number).click()
  await expect(p).toHaveURL(first.link)
  await p.goto(report)
  await expect(list).toContainText("当前条件下没有明细")
})
