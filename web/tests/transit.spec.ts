// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  button,
  colleague,
  dialog,
  field,
  fill,
  fit,
  link,
  lookup,
  open,
  peerAccess,
  save,
  test,
  unique,
} from "./support"

test("reserve guarantee headroom and require the authority reference", async ({
  page: p,
  browser,
  add,
}) => {
  const k = unique()
  const customer = await add("customers", { name: "Sender " + k })
  const lane = { origin: "GBLON", destination: "FRPAR", direction: "transit", mode: "road" }
  const c = await add("consols", {
    ...lane,
    mbl: k,
    carrier: "Transit",
    vessel: "Truck",
    voyage: "K" + k,
    etd: day(1),
    eta: day(2),
  })
  const j = await add("shipments", {
    ...lane,
    customer: customer.id,
    consol: c.id,
    hbl: "H" + k,
    equipment: "LTL",
    quantity: 1,
    goods: "Books",
    shipper: "Sender",
    consignee: "Retailer",
    packages: 5,
    weight: 30,
    volume: "1",
  })
  const peer = await colleague(browser, add, "manager")
  try {
    const review = await peerAccess(peer)
    const g = await add("work/transit-guarantees/0/new", {
      reference: "GRN" + k,
      program: "ncts",
      kind: "general",
      issuer: "Guarantor",
      authority: "Office",
      holder: "Holder",
      holder_code: k,
      currency: "GBP",
      limit: 1000,
      countries: [{ key: "GB" }, { key: "FR" }],
      modes: [{ key: "road" }],
      valid_from: day(-2),
      valid_until: day(10),
      source: "Conditions",
      evidence: "Confirmed",
    })
    await review(g.link.slice(1) + "/review", { decision: "accept", evidence: "Independent" }, g.version)
    await p.goto("/work/transit-movements")
    await open(p, "比选担保", {
      origin: lane.origin,
      destination: lane.destination,
      holder_code: k,
      amount: "700.10",
      start: day(1) + "T09:00",
      arrival_due: day(2) + "T12:00",
    })
    await field(dialog(p), "program").selectOption("ncts")
    await field(dialog(p), "mode").selectOption("road")
    await field(dialog(p), "currency").selectOption("GBP")
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("299.90")
    await button(dialog(p), "核对方案").click()
    await field(dialog(p), "phase").selectOption("whole")
    await fill(dialog(p), {
      reference: k,
      procedure: "T1",
      departure_office: "GB01",
      destination_office: "FR01",
      carrier: "Transit",
      vehicle: "Truck",
      seals: k,
      predecessor: "REF",
      basis: "Amount confirmed",
      evidence: "Route",
    })
    await lookup(p, "loads-0-shipment", j.number)
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待审")
    const r = p.url()
    await peer.goto(r)
    await open(peer, "复核并占用担保", { evidence: "Independent" })
    await field(dialog(peer), "decision").selectOption("accept")
    await save(peer)
    await expect(peer.locator("h1 .badge")).toHaveText("待递交")
    await link(peer, "GRN" + k)
      .first()
      .click()
    await expect(peer.locator("h1 .badge")).toHaveText("在用")
    await expect(peer.getByText("299.90", { exact: true }).first()).toBeVisible()
    await p.goto(r)
    await open(p, "登记转关事件", {
      office: "GB01",
      reference: k,
      identifier: "MSG1",
      at: day(-1) + "T10:00",
      evidence: "Receipt",
    })
    await field(dialog(p), "kind").selectOption("file")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已递交")
    await fit(p)
  } finally {
    await peer.close()
  }
})
