// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { button, dialog, open, fill, save, type Add } from "./support"
import { day } from "../src/labels"

export async function pack(
  p: Page,
  add: Add,
  token: string,
  destination = "DEHAM",
  code = "QHSU6578927",
  offset = 0,
) {
  const local = (n: number) => day(n + offset)
  const party = await add("customers", { name: "Shore " + token })
  const lane = { origin: "CNSHA", destination }
  const vessel = await add("consols", {
    ...lane,
    carrier: "Line",
    voyage: token,
    vessel: "Relay",
    mbl: "D-" + token,
    etd: local(2),
    eta: local(23),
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
    ready_on: local(-5),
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
    local(days) + "T" + String(hour).padStart(2, "0") + ":00:00+08:00"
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
      code,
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
  await fill(dialog(p), { at: local(-4) + "T12:00", evidence: "Loader" })
  await save(p)
  await open(p, "完成封装", { at: local(-4) + "T13:00", seal: "S" + token, evidence: "Check" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已封装")
  return { party, unit, vessel }
}
