// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { open, button, field, dialog, fit, save } from "./support"
import type { File, Work } from "./forwarder"

export async function oceanMovement(f: File) {
  const { ops, manager, job, url, day, at, carrier, lane, inbound, customer, tag, capture } = f
  const p = ops.page,
    lead = manager.page
  const code = "CSQU3054383",
    seal = "SL-301"
  const hbl = "H-300",
    mbl = "BELL-M-301"
  const route = {
    origin: lane.origin,
    destination: lane.destination,
    direction: lane.direction,
    mbl,
    carrier,
    vessel: "Core",
    voyage: "NW39",
    etd: day(-20),
    eta: day(-4),
  }
  const bookingData = { service_ref: "ADV-" + tag, service: "lcl", shipper: "Pine", consignee: "Office" }
  let book: Work, unit: { link: string; id: number }
  const sync = async (verb = "progress", date = "") => {
    const facts = date ? { at: date, evidence: "Signed voyage receipt " + verb } : {}
    const selected = await ops.option(book, verb, facts)
    await ops.act(book, "post-progress", {
      ...selected,
      evidence: "Compared to the dated carrier notice",
    })
  }
  const chain = async (section: string) =>
    (await ops.read("/evidence" + url + "/chain?section=" + section)).results
  const entry = async (section: string, kind: string) => {
    const found = (await chain(section)).filter((r: { kind: string }) => r.kind === kind)
    expect(found).toHaveLength(1)
    const id = found[0].id
    return { link: "/work/" + kind + "/" + id, id }
  }
  const move = (action: string, date: string, status?: number) =>
    ops.act(
      unit,
      action,
      {
        at: date,
        station: ["board", "gate"].includes(action) ? "Yangshan" : "Hamburg",
        evidence: "Terminal event " + action,
      },
      status,
    )
  if (inbound) {
    const agent = await f.admin("customers", {
      name: "Meridian Forwarding",
      country: "CN",
      relations: ["agent"],
    })
    const manifest = [
      "customer,hbl,kind,unit,type,seal,pieces,weight,volume,shipper,consignee,goods,category,shipment,sku,marks",
      [
        customer.number,
        hbl,
        "house",
        code,
        "40HQ",
        seal,
        5,
        250,
        5,
        "Ship",
        "Luce",
        "Lamps",
        "general",
        job.number,
        "",
        "STR",
      ].join(","),
    ].join("\n")
    const path = "/work/ocean-bookings/0/"
    const check = await ops.write<{ preview: { options: { values: object }[] } }>(path + "read-advice", {
      ...route,
      ...bookingData,
      partner: agent.id,
      carrier_ref: "BL-451",
      at: at(-22, 1),
      received: at(-22, 3),
      pieces: 5,
      weight: "250",
      volume: "5",
      confirmation: "Agent release 2",
      manifest,
    })
    book = await ops.write<Work>(path + "import-advice", {
      ...check.preview.options[0].values,
      evidence: "Checked shipper seal and house manifest",
    })
    await sync()
    unit = await entry("freight", "sea-units")
    const origin = { at: at(-21, 10), station: "Shanghai terminal", evidence: "Origin report" }
    await ops.act(
      book,
      "origin",
      {
        ...origin,
        units: [{ unit: String(unit.id), seal: "WRONG", pieces: 5, weight: 250, volume: 5 }],
      },
      400,
    )
    await p.goto(book.link)
    await open(p, "核实上游装船", {
      at: day(-21) + "T13:00",
      station: "Shanghai terminal",
      evidence: "Verified seal from agent's load sheet",
    })
    await expect(field(dialog(p), "units-0-seal")).toHaveValue(seal)
    await save(p)
    await expect(p.locator(".work-board")).toContainText("已装船")
  } else {
    await ops.write(url, { hbl, ready_on: day(-23) }, (await ops.read(url)).version, { patch: true })
    const consol = await ops.write("/consols", { ...route, mode: lane.mode, cutoff: day(-21) })
    book = await ops.write<Work>("/work/ocean-bookings/0/new", {
      ...bookingData,
      consol: consol.id,
      max_weight: 1000,
      max_volume: 20,
      equipment: "20GP",
      terms: "LCL handling",
    })
    await ops.act(book, "attach", {
      items: [{ shipment: job.id }],
      evidence: "All five pieces reserved",
    })
    await ops.act(book, "request", { at: at(-22, 1), evidence: "Space requested" })
    await ops.act(book, "reply", {
      at: at(-22, 2),
      reply: "accept",
      reference: "BKG-" + tag,
      evidence: "Allocated by carrier",
    })
    await sync()
    expect((await ops.read(url)).stage).toBe("booked")
    unit = await ops.act(book, "unit", {
      code,
      tare: 2000,
      gross_limit: 30000,
      cube_limit: 32,
      at: at(-21, 1),
      evidence: "Equipment interchange receipt",
    })
    const load = await ops.option(unit, "plan", { split: true })
    await ops.act(unit, "pack", { ...load, at: at(-21, 2), evidence: "CFS checks 5 packages" })
    await ops.act(unit, "seal", { seal, at: at(-21, 3), evidence: "Seal recorded" })
    await ops.act(unit, "mass", {
      method: "sum",
      kg: 2250,
      measured: at(-21, 4),
      signed_by: "Weighing officer",
      provider: "Scale",
      authorization: "Certificate",
      evidence: "VGM sheet",
    })
    await ops.act(unit, "mass-receipts", {
      carrier_ref: "Carrier",
      terminal_ref: "Terminal",
      carrier_at: at(-21, 5),
      terminal_at: at(-21, 5),
    })
    await move("gate", at(-21, 6))
    await sync()
    await ops.confirm(
      "shipments.advance",
      { stage: "cleared", occurred_on: day(-21), evidence: "Export released" },
      await ops.read(url),
    )
    await move("board", at(-21, 10))
  }
  const manifest = (await ops.read(book.link)).content.extra
  expect(manifest.shipments).toEqual([job.id])
  expect(manifest.partner_space).toBe(inbound)
  const documents = []
  for (const scope of ["master", manifest.references[0]]) {
    const bill = await ops.act(book, "draft-bill", {
      scope,
      kind: "waybill",
      issuer: scope === "master" ? carrier : "Ocean Forwarding",
      freight: "prepaid",
      notify: "Consignee",
      original_count: 0,
      evidence: "Matched actual cargo",
    })
    documents.push(bill)
    const proof = (n: number) => ({
      at: at(-21, n),
      reference: "REF-" + scope + "-" + n,
      evidence: "Signed waybill evidence",
    })
    await ops.act(bill, "send", { ...proof(8), flow: inbound ? "receive" : "send" })
    await manager.act(bill, "review", { ...proof(9), decision: "approve" })
    await ops.act(bill, "issue", {
      ...proof(12),
      issued_at: at(-21, 12),
      signed_by: "Line agent",
      clause: "board",
    })
  }
  const [master, house] = documents
  await p.goto(book.link)
  await expect(p.locator(".work-board")).toContainText(job.number)
  await open(p, "核对实际开航", { at: day(-20) + "T11:00", evidence: "Carrier departure at Yangshan" })
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText(job.number)
  await capture(p, "movement")
  await button(dialog(p), "核对方案").click()
  await field(dialog(p), "evidence").fill("Actual sailing verified")
  await save(p)
  expect((await ops.read(url)).stage).toBe("departed")
  await sync("arrived", at(-4, 1))
  expect((await ops.read(url)).stage).toBe("arrived")
  await move("land", at(-4, 2))
  if (inbound)
    await ops.confirm(
      "shipments.advance",
      { stage: "cleared", occurred_on: day(-4), evidence: "Import released" },
      await ops.read(url),
    )
  const release = (document: Work, d: number) =>
    manager.act(document, "release", {
      at: at(d, 4),
      reference: "REF-DO-" + document.id,
      evidence: "Signed release",
      authority: "Confirmed",
      order: "DO-" + document.id,
      valid_until: at(2, 8),
    })
  await move("out", at(-4, 6), 400)
  await release(master, -4)
  await move("out", at(-4, 6))
  await p.goto(unit.link)
  await open(p, "拆箱点收", {
    at: day(-3) + "T10:00",
    "items-0-received": "4",
    "items-0-discharge": "One carton missing",
    evidence: "Received four of five",
  })
  await save(p)
  const claim = await entry("transit", "sea-claims")
  await move("return", at(-2, 6), 400)
  await lead.setViewportSize({ width: 390, height: 844 })
  await lead.goto(claim.link)
  await open(lead, "核准差异处理", {
    at: day(-3) + "T15:00",
    recovered: "1",
    evidence: "Rescanned carton at the adjacent bay",
  })
  await field(dialog(lead), "action").selectOption("recovered")
  await fit(lead)
  await capture(lead, "short-phone")
  await save(lead)
  await expect(lead.locator("h1 .badge")).toHaveText("全部补回")
  await ops.write(
    url + "/advance",
    { stage: "delivered", occurred_on: day(-2), evidence: "House not released yet" },
    (await ops.read(url)).version,
    { status: 400 },
  )
  await release(house, -2)
  await p.reload()
  await open(p, "确认还箱", {
    at: day(-2) + "T15:00",
    station: "Depot",
    evidence: "Empty equipment receipt",
  })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已归还")
  await lead.setViewportSize({ width: 1440, height: 960 })
  return { booking: book.id, house: house.id, incident: claim.id }
}
