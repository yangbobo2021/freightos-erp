// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  button,
  dialog,
  field,
  open,
  save,
  fit,
  unique,
  currentRecord,
  colleague,
  lookup,
} from "./support"

test("Replace a withdrawn shipper credential, reconcile an import shortage and release only verified pieces", async ({
  page: p,
  add,
  browser,
}) => {
  const key = unique(),
    date = day(-4)
  const stamp = (hour: string) => date + "T" + hour + ":00+08:00"
  const qty = { weight: "130", volume: "1.2" }
  const customer = await add("customers", { name: "River books " + key })
  const shipper = "Muller media " + key
  const lane = { mode: "air", origin: "DEFRA", destination: "CNPVG", direction: "import" }
  const c = await add("consols", {
    ...lane,
    carrier: "Pine Air",
    vessel: "A330",
    voyage: "PN761",
    etd: date,
    eta: date,
    mbl: "943-12345675",
  })
  const j = await add("shipments", {
    ...lane,
    ...qty,
    consol: c.id,
    customer: customer.id,
    equipment: "LOOSE",
    packages: 12,
    quantity: 1,
    goods: "Printed books",
    hbl: "HB-" + key,
    shipper,
    consignee: "River books",
  })
  const f = await add("work/flights/0/new", {
    ...qty,
    pieces: 12,
    origin: "FRA",
    destination: "PVG",
    carrier: "Pine Air",
    code: "PN761",
    aircraft: "A330",
    cutoff: stamp("06"),
    depart: stamp("09"),
    arrive: stamp("21"),
    reference: "Booking sheet " + key,
  })
  const file = await add("work/air-files/0/new", {
    ...qty,
    pieces: 12,
    consol: c.id,
    origin_agent: "Frankfurt",
    destination_agent: "Shanghai",
    prealert: key,
  })
  const url = "/shipments/" + j.id
  const m = await colleague(browser, add, "manager")
  const next = (hour: string) => day(-3) + "T" + hour + ":00"
  const credential = async (ref: string, expires: string) => {
    await p.goto("/work/air-credentials")
    await open(p, "登记资质", {
      shipper,
      origin: "FRA",
      issuer: "Forwarding network",
      reference: ref,
      valid_from: day(-20),
      valid_until: expires,
    })
    await lookup(p, "customer", customer.number)
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    return p.url()
  }
  const verify = async (ref: string) => {
    const link = await credential(ref, day(15))
    await m.goto(link)
    await open(m, "复核资质", { evidence: "Issuer confirmed " + ref })
    await save(m)
    await p.goto(file.link)
    await open(p, "复核运单", { evidence: "Checked " + ref })
    await field(dialog(p), "house").selectOption({ index: 1 })
    await lookup(p, "credential", ref)
    await save(p)
    return link
  }
  async function act(path: string, cmd: string, data: object) {
    return await add(path.slice(1) + "/" + cmd, data, (await currentRecord(p, path)).version)
  }
  async function advance(stage: string, occurred_on = date) {
    await act(url, "advance", { stage, occurred_on, evidence: "Import record " + stage })
  }
  try {
    await credential("EX-" + key, day(-2))
    await expect(p.locator("main")).toContainText("当前日期不在资质有效期间内")
    const old = await verify("C1-" + key)
    const h = (await currentRecord(p, file.link)).content.extra.houses[0]
    const b = await act(file.link, "request", {
      allocations: [{ house: String(h.id), ...qty, pieces: 12 }],
      flights: [{ flight: f.id }],
      recorded: true,
      request_ref: "R-" + key,
      confirmation: "Accepted",
    })
    await advance("booked")
    await act(b.link, "pack", { receipt: "Warehouse tally" })
    await m.goto(old)
    await open(m, "撤销资质", { evidence: "Authority replaced this entry" })
    await save(m)
    await p.goto(b.link)
    await open(p, "登记收运", { at: date + "T05:30", evidence: "Warehouse receipt" })
    await button(dialog(p), "确认").click()
    await expect(dialog(p).getByRole("alert")).toContainText("撤销")
    await verify("C2-" + key)
    await act(b.link, "receive", { at: stamp("05"), evidence: "Accepted with current credential" })
    await act(b.link, "depart", { at: stamp("09"), evidence: "Uplift" })
    await advance("departed")
    await p.goto(b.link)
    await open(p, "航段到货理货", {
      at: date + "T21:00",
      "tallies-0-pieces": "10",
      evidence: "Received ten of twelve",
    })
    await save(p)
    await p.getByRole("link", { name: /^AIH\d+/ }).click()
    await open(p, "登记补到", { at: next("06"), pieces: "1", evidence: "One more carton" })
    await save(p)
    await open(p, "核对未补回", {
      at: next("09"),
      pieces: "1",
      reply: "Airline final tracing report",
      evidence: "Customer service handover",
    })
    await save(p)
    await expect(button(p, "登记补到")).toHaveCount(0)
    await m.goto(p.url())
    await open(m, "复核未补回", { at: next("10"), evidence: "Checked airline response" })
    await field(dialog(m), "decision").selectOption("approve")
    await save(m)
    await expect(m.locator("h1 .badge")).toHaveText("已核准未补回")
    await p.goto(b.link)
    await open(p, "核对本段交接", { evidence: "Eleven arrived, one under claim" })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("到货已核对")
    await advance("arrived", day(-3))
    await p.goto(file.link)
    await open(p, "到货拆单", { received: next("11"), evidence: "Breakdown receipt" })
    await save(p)
    const difference = p.locator(".work-block").filter({ hasText: "少到后的交付核对" })
    await difference.getByRole("link", { name: /^DH\d+/ }).click()
    await open(p, "核对交付范围", {
      weight: "118",
      goods: "Books 11 cartons",
      agreed_at: next("12"),
      customer: "Agreed eleven",
      evidence: "Weight and claim checked",
    })
    await expect(field(dialog(p), "packages")).toHaveValue("11")
    await save(p)
    await m.goto(p.url())
    await open(m, "独立核准", { at: next("13"), evidence: "Approved client instructions" })
    await field(dialog(m), "decision").selectOption("approve")
    await save(m)
    await advance("cleared", day(-3))
    await p.goto(file.link)
    await open(p, "分单放货", { release_to: "River books", at: next("14"), evidence: "Released eleven" })
    await field(dialog(p), "house").selectOption({ index: 1 })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已放货")
    await p.setViewportSize({ width: 390, height: 844 })
    await fit(p)
    await difference.getByRole("link", { name: /^DH\d+/ }).click()
    await open(p, "登记实收", {
      at: next("15"),
      pieces: "11",
      person: "Recipient",
      reference: "RC-" + key,
      evidence: "Signed at warehouse",
    })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已签收")
    await fit(p)
    const job = await currentRecord(p, url)
    expect([job.stage, job.packages, job.delivery_variance.released]).toEqual(["delivered", 12, 11])
  } finally {
    await m.close()
  }
})
