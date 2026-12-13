// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, colleague, button, dialog, save, open, fill, fit, field } from "./support"
import { connected, release } from "./office"
import { utc } from "./river"
import { day } from "../src/labels"

test("The destination reviews the FCL seal and local manifest without asserting origin events", async ({
  page,
  add,
  browser,
}) => {
  const { a, b, client } = await connected(page, add)
  const lane = { origin: "CNSHA", destination: "USLAX" }
  const group = await a("consols", {
    ...lane,
    mbl: "HBR-A010",
    carrier: "Core Line",
    voyage: "LA-38",
    vessel: "Dory",
    etd: day(2),
    eta: day(20),
  })
  const j = await a("shipments", {
    ...lane,
    customer: client.id,
    goods: "Accessories",
    shipper: "Factory A",
    consignee: "Outlet B",
    hbl: "HBR-H011",
    ready_on: day(-5),
    quantity: 1,
    equipment: "20GP",
    packages: 5,
    volume: 4,
    weight: 325,
  })
  const booking = await a("work/ocean-bookings/0/new", {
    consol: group.id,
    service_ref: "SEA-15",
    service: "fcl",
    equipment: "20GP",
    max_weight: 1000,
    max_volume: 20,
    shipper: "Shanghai Forwarder",
    consignee: "Long Beach Agency",
    terms: "Our agreement",
  })
  const path = booking.link.slice(1)
  await a(path + "/attach", { items: [{ shipment: j.id }], evidence: "Allocated" }, 1)
  await a(path + "/request", { at: utc(-95), evidence: "Submitted" }, 2)
  await a(
    path + "/reply",
    { at: utc(-90), reply: "accept", reference: "PCK-917", evidence: "Private transport proof" },
    3,
  )
  const p = await colleague(browser, a, "ops"),
    reviewer = await colleague(browser, a, "manager"),
    r = await colleague(browser, b, "ops")
  try {
    await p.goto(booking.link)
    await open(p, "接收箱或批次", {
      code: "CSQU3054383",
      tare: "2200",
      gross_limit: "29000",
      cube_limit: "28",
      at: day(-2) + "T08:00",
      evidence: "EIR",
    })
    await field(dialog(p), "part").selectOption({ index: 1 })
    await save(p)
    await open(p, "建议分装")
    await button(dialog(p), "查看方案").click()
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), { at: day(-2) + "T09:00", evidence: "Stuffed" })
    await save(p)
    await open(p, "完成封装", { at: day(-2) + "T10:00", seal: "S-890", evidence: "Seal checked" })
    await save(p)
    await release(p, reviewer, group.number)
    await r.goto("/handover/in")
    await r.getByRole("link", { name: "查看交接" }).click()
    await expect(r.locator("main")).toContainText("S-890")
    await expect(r.locator("main")).not.toContainText("Private transport proof")
    await open(r, "核对接收")
    await field(dialog(r), "method").selectOption("ocean")
    await button(dialog(r), "客户").first().click()
    await dialog(r).locator(".picker button").filter({ hasText: "目的港客户乙" }).click()
    await button(dialog(r), "预览接收").click()
    await expect(dialog(r)).toContainText("1 个箱或批次")
    await field(dialog(r), "checked").check()
    await fill(dialog(r), { evidence: "核实箱号、封志、货量及代理预报" })
    await save(r, "确认接收")
    await expect(r.getByRole("heading", { name: /已接收/ })).toBeVisible()
    await r.setViewportSize({ width: 390, height: 844 })
    await fit(r)
    await r.getByRole("link", { name: /^SB/ }).click()
    await expect(r.locator("main")).toContainText("CSQU3054383")
    await expect(r.locator("main")).toContainText("预报待核")
    await expect(r.locator("main")).toContainText("本地映射清单")
  } finally {
    await p.close()
    await reviewer.close()
    await r.close()
  }
})
