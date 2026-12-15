// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { open, button, field, dialog, fit, save } from "./support"
import type { File, Work } from "./forwarder"

// Commercial quote, carrier booking and actual handling all point to the same house.
// Enter dated carrier receipts in the application's supported late-entry flow.
export async function airMovement(f: File) {
  const { ops, job, url, day, at, weight, volume, pieces, carrier, lane, inbound, party, tag, capture } =
    f
  const p = ops.page
  const mawb = "911-12345675",
    house = "PF-0770"
  const code = "PN277"
  const common = {
    carrier,
    code,
    origin: "PVG",
    destination: "FRA",
    depart: at(-4, 5),
    arrive: at(-3, 2),
  }
  const totals = {
    pieces,
    weight,
    volume,
    prealert: "PF-" + tag,
    origin_agent: "PVG Office",
    destination_agent: "FRA Hub",
  }
  let file: Work, unit: Work | undefined
  if (inbound) {
    const manifest = [
      "customer,hawb,kind,shipper,consignee,pieces,weight,volume,goods,category,equipment,quantity,shipment",
      [
        party,
        house,
        "house",
        "Ship",
        "Luce",
        pieces,
        weight,
        volume,
        f.goods,
        "general",
        "LOOSE",
        1,
        job.number,
      ].join(","),
    ].join("\n")
    const source = {
      ...totals,
      mawb,
      carrier,
      manifest,
      sectors: [common],
      confirmation: "Confirmed by Pine Air",
    }
    const path = "/work/air-files/0/"
    const review = await ops.write<{ preview: { options: { values: object }[] } }>(
      path + "read-advice",
      source,
    )
    file = await ops.write<Work>(path + "import-advice", {
      ...review.preview.options[0].values,
      evidence: "Manifest and house checked",
    })
  } else {
    const consol = await ops.write("/consols", {
      ...lane,
      carrier,
      mbl: mawb,
      vessel: "A330",
      voyage: code,
      etd: day(-4),
      eta: day(-3),
    })
    await ops.write(
      url,
      { consol: consol.id, hbl: house, ready_on: day(-5) },
      (await ops.read(url)).version,
      { patch: true },
    )
    file = await ops.write<Work>("/work/air-files/0/new", { ...totals, consol: consol.id })
  }
  const houses = (await ops.read(file.link)).content.extra.houses
  expect(houses).toHaveLength(1)
  const part = houses[0]
  expect(part).toMatchObject({ shipment: job.id, label: house })
  await p.goto(file.link)
  await expect(p.locator(".work-board")).toContainText(house)
  await open(p, "复核运单", { evidence: "Handover sheet and manifest signed" })
  await field(dialog(p), "house").selectOption(String(part.id))
  await save(p)
  const advance = async (values: object = {}) => {
    const option = await ops.option(file, "progress", values)
    await ops.act(file, "post-progress", {
      ...option,
      evidence: "Matched handling records to the flight",
    })
  }
  if (!inbound) {
    const flight = await ops.write<Work>("/work/flights/0/new", {
      ...common,
      aircraft: "A330",
      reference: "Carrier schedule PN277",
      cutoff: at(-4, 4),
      pieces: 24,
      weight: "240",
      volume: "2.4",
    })
    await ops.act(file, "request", {
      flights: [{ flight: flight.id }],
      allocations: [{ house: String(part.id), ...part.remaining }],
      request_ref: "Booking " + tag,
      recorded: true,
      confirmation: "Confirmed PN277",
      applied_at: at(-5, 3),
      answered_at: at(-5, 4),
    })
    await advance({ booked_on: day(-5) })
    expect((await ops.read(url)).stage).toBe("booked")
    unit = await ops.write<Work>("/work/air-units/0/new", {
      flight: flight.id,
      code: "AKE19878ZZ",
      owner: "Pine",
      tare: "80",
      gross_limit: "250",
      cube_limit: "1.9",
    })
  }
  const trace = () => ops.read(url + "/air-trace")
  const origin = await trace()
  expect(origin.batches).toHaveLength(1)
  const booking = { link: "/work/air-bookings/" + origin.batches[0].id }
  if (unit) {
    const suggestion = await ops.option(booking, "propose", { loose: false })
    await ops.act(booking, "pack", { ...suggestion, receipt: "PVG build-up 12 cartons" })
    await ops.act(booking, "receive", { at: at(-4, 2), evidence: "Ramp signed for 12" })
    await ops.act(unit, "seal", { seal: "PVG077" })
    await advance()
    expect((await ops.read(url)).stage).toBe("loaded")
    await ops.confirm(
      "shipments.advance",
      { stage: "cleared", occurred_on: day(-4), evidence: "PVG export release" },
      await ops.read(url),
    )
  } else {
    await ops.act(booking, "station", {
      at: at(-4, 2),
      agent: carrier,
      evidence: "Origin ground handler receipt",
    })
  }
  await ops.act(booking, "depart", { at: at(-4, 5), evidence: "Uplift PN277" })
  await p.goto(booking.link)
  await open(p, "航段到货理货", {
    at: day(-3) + "T14:00",
    "tallies-0-pieces": "10",
    evidence: "Only 10 of 12 cartons arrived",
  })
  await save(p)
  const short = await trace()
  expect(short.totals.missing).toBe(2)
  await ops.act(booking, "handover", { evidence: "Delivery not yet allowed" }, 400)
  await p.setViewportSize({ width: 390, height: 844 })
  await p.getByRole("link", { name: /^AIH\d+/ }).click()
  await p.waitForURL(/\/work\/air-incidents\/\d+$/)
  await p.reload()
  await open(p, "登记补到", {
    at: day(-3) + "T15:00",
    pieces: "1",
    evidence: "Extra carton on second trolley",
  })
  await fit(p)
  await capture(p, "short-phone")
  await save(p)
  expect((await trace()).totals.missing).toBe(1)
  await ops.act(booking, "handover", { evidence: "Still one short" }, 400)
  await open(p, "登记补到", {
    at: day(-3) + "T16:00",
    pieces: "1",
    evidence: "Adjacent trolley rescanned",
  })
  await save(p)
  await expect(button(p, "登记补到")).toHaveCount(0)
  await ops.act(booking, "handover", { evidence: "All 12 handed over" })
  if (unit) await ops.act(unit, "return", { evidence: "Unit returned" })
  await ops.act(file, "reconcile", { received: at(-3, 18), evidence: "Warehouse reconciliation" })
  await advance(inbound ? { booked_on: day(-5) } : {})
  expect((await ops.read(url)).stage).toBe("arrived")
  if (inbound)
    await ops.confirm(
      "shipments.advance",
      { stage: "cleared", occurred_on: day(-2), evidence: "Import released" },
      await ops.read(url),
    )
  await p.setViewportSize({ width: 1440, height: 960 })
  await p.goto(file.link)
  await open(p, "分单放货", { release_to: "Luce", at: day(-2) + "T13:30", evidence: "FRA release 0770" })
  await field(dialog(p), "house").selectOption(String(part.id))
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已放货")
  const final = await trace()
  expect(final.totals).toMatchObject({ received: 10, recovered: 2, recorded: 12, missing: 0 })
  expect(final.issues[0].history).toHaveLength(2)
  await p.goto(url)
  await expect(p.locator(".house-flight")).toContainText("已交接")
  await p.locator(".house-flight").scrollIntoViewIfNeeded()
  await capture(p, "movement")
  return { booking: origin.batches[0].id, house: part.id, incident: short.issues[0].id }
}
