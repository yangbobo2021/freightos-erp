// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  open,
  fill,
  button,
  dialog,
  field,
  fit,
  link,
  save,
  unique,
  lookup,
  currentRecord,
} from "./support"
import { utc } from "./river"

test("plan from a shipment, retain the basis and commit a two-house space request once", async ({
  page: p,
  add,
}) => {
  const id = unique()
  const customer = await add("customers", { name: "Canyon " + id })
  const lane = { origin: "CNPVG", destination: "SGSIN" }
  const first = {
    ...lane,
    mode: "air",
    equipment: "LOOSE",
    quantity: 1,
    goods: "Rice",
    weight: "28",
    volume: "0.2",
    customer: customer.id,
  }
  const a = await add("shipments", first),
    b = await add("shipments", { ...first, packages: 3, hbl: "H2" + id })
  await add("work/flights/0/new", {
    ...lane,
    code: "CZ7712",
    carrier: "Pine Air",
    depart: utc(22),
    arrive: utc(28),
    cutoff: utc(18),
    pieces: 6,
    weight: "56",
    volume: "0.4",
    reference: "Inventory",
    aircraft: "A330",
  })
  const stock = await add("work/waybills/0/new", {
    prefix: "917",
    carrier: "Pine Air",
    quantity: 1,
    start: 5001411,
    supply: "Stock",
  })
  await p.goto("/shipments/" + a.id)
  await open(p, "智能配舱")
  await expect(field(dialog(p), "jobs-0-shipment")).toHaveValue(new RegExp(a.number))
  await fill(dialog(p), { "jobs-0-house": "H1" + id, "jobs-0-pieces": "3" })
  await button(dialog(p), "添加行").click()
  await lookup(p, "jobs-1-shipment", b.number)
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice").first()).toContainText("CZ7712")
  await expect(p.locator(".work-choice").first()).toContainText("H2" + id)
  await button(dialog(p), "核对方案").first().click()
  await expect(p.locator(".work-selection")).toContainText("CZ7712")
  await expect(field(dialog(p), "carrier")).toHaveValue("Pine Air")
  await button(dialog(p), "重新选择").click()
  await expect(field(dialog(p), "jobs-0-house")).toHaveValue("H1" + id)
  await button(dialog(p), "查看方案").click()
  await button(dialog(p), "核对方案").first().click()
  await lookup(p, "stock", stock.number)
  await fill(dialog(p), {
    request_ref: "C" + id,
    origin_agent: "PVG",
    destination_agent: "SIN",
    prealert: "Agent " + id,
    evidence: "Instructions signed",
  })
  await save(p)
  await expect(p.locator(".work-board")).toContainText(stock.number)
  await expect(p.locator(".work-board")).toContainText("待承运确认")
  await expect(p.locator(".work-board")).toContainText("H1" + id)
  await expect(p.locator(".work-board")).toContainText("H2" + id)
  await link(p, a.number).click()
  await expect(p.locator(".house-flight")).toContainText("待承运确认")
  await expect(p.locator(".voyage-line")).toContainText("ETA · —")
  await p.setViewportSize({ width: 390, height: 840 })
  await fit(p)
  await p.locator(".house-flight").getByRole("link", { name: /^AB/ }).click()
  await open(p, "承运确认", { evidence: "Carrier response " + id })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已确认")
  for (const job of [a, b]) {
    const response = await currentRecord(p, "/shipments/" + job.id)
    expect(response.air_plan.confirmed).toBe(3)
    expect(response.air_plan.phase).toBe("confirmed")
    expect(response.stage).toBe("draft")
  }
})
