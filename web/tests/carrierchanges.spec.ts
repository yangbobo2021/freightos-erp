// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, field, dialog, fit, save, currentRecord, unique } from "./support"
import { utc } from "./river"
import { day } from "../src/labels"

test("Air notice from the dashboard traces evidence, short connections and booking work", async ({
  page: p,
  add,
}) => {
  const id = unique()
  const customer = await add("customers", { name: "Amber " + id })
  const lane = { origin: "CNPVG", destination: "DEFRA", mode: "air", direction: "export" }
  const shipment = {
    ...lane,
    carrier: "Nettle Air",
    vessel: "A330",
    voyage: "NT736",
    mbl: "935-12345675",
    etd: day(1),
    eta: day(2),
  }
  const master = await add("consols", shipment)
  const freight = { weight: "85", volume: "1.4" }
  const job = await add("shipments", {
    ...lane,
    ...freight,
    customer: customer.id,
    goods: "Shoes",
    packages: 5,
    shipper: "ABC",
    consignee: "DEF",
    quantity: 1,
    equipment: "LOOSE",
    hbl: "HA" + id,
    consol: master.id,
  })
  const file = await add("work/air-files/0/new", {
    ...freight,
    pieces: 5,
    consol: master.id,
    prealert: "New air booking",
    origin_agent: "Shanghai",
    destination_agent: "Frankfurt",
  })
  const flight = (code: string, origin: string, destination: string, a: number, b: number) =>
    add("work/flights/0/new", {
      code,
      origin,
      destination,
      carrier: shipment.carrier,
      aircraft: "A330",
      cutoff: utc(a - 1),
      depart: utc(a),
      arrive: utc(b),
      reference: "Carrier agreement",
      weight: "180",
      volume: "3.7",
      pieces: 9,
    })
  const first = await flight("NT736", "PVG", "DOH", 12, 20)
  const second = await flight("NT737", "DOH", "FRA", 23, 31)
  const view = await currentRecord(p, file.link)
  const booking = await add(
    file.link.slice(1) + "/request",
    {
      allocations: [{ house: String(view.content.extra.houses[0].id), ...freight, pieces: 5 }],
      flights: [{ flight: first.id }, { flight: second.id }],
      request_ref: "OP-" + id,
    },
    view.version,
  )
  await add(
    booking.link.slice(1) + "/accept",
    { evidence: "Approved itinerary" },
    (await currentRecord(p, booking.link)).version,
  )
  const later = utc(22)
  const body = [
    "Flight NT736 PVG-DOH",
    "MAWB " + shipment.mbl,
    "Revised ETA: " + later,
    "For carrier staff only",
    "> Flight NT999 cancelled",
  ].join("\n")
  await p.goto("/")
  await field(p, "instruction").fill(body)
  await expect(p.locator(".goal-kind option:checked")).toContainText("承运改期")
  await button(p.locator(".plan-box"), "核对通知").click()
  await expect(field(dialog(p), "body")).toHaveValue(body)
  await expect(field(dialog(p), "mode")).toHaveValue("air")
  await save(p, "登记并查找班次")
  await expect(p).toHaveURL(/carrier-notices\/\d+$/)
  const url = new URL(p.url()).pathname
  await expect(p.locator(".chg-candidate:not(.disabled)")).toHaveCount(1)
  await expect(p.locator(".chg-candidate:not(.disabled)")).toContainText("NT736")
  await expect(p.locator(".chg-candidate.disabled")).toContainText("NT737")
  await expect(p.locator(".chg-candidate.disabled button")).toHaveCount(0)
  await button(p, "核对变更").click()
  const eta = p.locator(".chg-choose").filter({ hasText: "预计抵达" })
  await expect(eta.locator("option:checked")).toContainText("建议采用")
  await eta.locator(".chg-cite").click()
  await expect(p.locator(".chg-line:focus")).toContainText(later)
  await field(p, "evidence").fill("Airline mail 104")
  await button(p, "预览业务影响").click()
  await expect(p.locator(".chg-connection")).toContainText("转机 60 分钟，最低 90 分钟 · 少 30 分钟")
  await expect(p.locator(".chg-job")).toContainText(job.number)
  await expect(p.locator(".chg-movement")).toContainText("需改配")
  await expect(p.locator(".chg-movement")).toContainText("NT737")
  expect((await currentRecord(p, booking.link)).content.extra.review).toBe(false)
  await p.setViewportSize({ width: 375, height: 810 })
  await fit(p)
  await button(p, "确认更新计划").click()
  await expect(p.locator(".chg-confirm")).toBeVisible()
  await field(p, "checked").check()
  await button(p, "确认更新计划").click()
  await expect(p.locator(".chg-result")).toContainText("待跟进")
  await fit(p)
  const updated = await currentRecord(p, url)
  expect(updated.actions).toHaveLength(1)
  expect(updated.actions[0].result.tasks[0].shipment).toBe(job.number)
  await p.locator(".chg-follow a").click()
  await expect(p).toHaveURL(new RegExp(booking.link + "$"))
  expect((await currentRecord(p, booking.link)).content.extra.review).toBe(true)
})

test("Ocean email follows the original sailing, flags changed dates and keeps messages private", async ({
  page: p,
  add,
}) => {
  const id = unique()
  const customer = await add("customers", { name: "Cedar " + id })
  const lane = { mode: "ocean", direction: "import", origin: "NLRTM", destination: "CNSHA" }
  const mbl = "GL-" + id
  const c = await add("consols", {
    ...lane,
    carrier: "Gold Leaf",
    vessel: "Pier",
    voyage: "322A",
    mbl,
    etd: day(4),
    eta: day(27),
    cutoff: day(2),
  })
  const j = await add("shipments", {
    ...lane,
    customer: customer.id,
    quantity: 1,
    equipment: "20GP",
    consol: c.id,
    hbl: "GLP-" + id,
  })
  const mail = [
    "From: Lines <team@example.org>",
    "Subject: Sailing change " + id,
    "MIME-Version: 1.0",
    "Content-Type: text/plain; charset=UTF-8",
    "",
    "MBL: " + mbl,
    "New voyage: 918A",
    "ETA " + day(30),
    "Internal ref AA991",
    "",
  ].join("\r\n")
  await p.goto("/carrier-notices")
  await button(p, "EN").click()
  await button(p, "Add carrier notice").click()
  await field(dialog(p), "mode").selectOption("ocean")
  await field(dialog(p), "file").setInputFiles({
    name: "sailing.eml",
    mimeType: "message/rfc822",
    buffer: Buffer.from(mail),
  })
  await save(p, "Save and find services")
  await expect(p.locator(".chg-candidate")).toContainText(mbl)
  await button(p, "Compare").click()
  await expect(p.locator(".chg-choose").filter({ hasText: "Voyage" })).toContainText("918A")
  await field(p, "evidence").fill("Sailing letter " + id)
  await button(p, "Preview impact").click()
  await expect(p.locator(".chg-job")).toContainText(j.number)
  await expect(p.locator(".chg-swap")).toHaveCount(2)
  await button(p, "Edit choices").click()
  await expect(field(p, "evidence")).toHaveValue("Sailing letter " + id)
  await button(p, "Preview impact").click()
  await field(p, "checked").check()
  await button(p, "Update schedule").click()
  await expect(p.locator(".chg-result")).toContainText("Pier")
  expect((await currentRecord(p, "/consols/" + c.id)).voyage).toBe("918A")
  const task = await p.locator(".chg-follow a").getAttribute("href")
  const work = await currentRecord(p, task!)
  expect(work.customer_draft.en).toContain("918A")
  expect(work.customer_draft.zh).not.toContain("Internal ref AA991")
  await p.locator(".chg-result summary").first().click()
  await expect(p.locator(".chg-swap")).toHaveCount(2)
  await p.setViewportSize({ width: 360, height: 780 })
  await fit(p)
  await p.goto("/carrier-notices")
  await p.getByLabel("Review status", { exact: true }).selectOption("posted")
  await p.getByRole("searchbox").fill(id)
  await expect(p.locator(".chg-rows")).toContainText("Sailing change " + id)
  await fit(p)
})

test("Unmatched notices stay in the action center until the team files or corrects them", async ({
  page: p,
  add,
}) => {
  const msg = await add("carrier-notices", {
    mode: "air",
    body: "主提单号 CN-" + unique() + "\n请核实船期",
  })
  await p.goto("/carrier-notices/" + msg.id)
  await button(p, "处理来件").click()
  await dialog(p).getByRole("combobox").first().selectOption("reroute")
  await field(dialog(p), "reason").fill("邮件误分")
  await save(p, "确认办理")
  await expect(p.locator(".chg-case .subtitle")).toContainText("海运")
  await button(p, "处理来件").click()
  await dialog(p).getByRole("combobox").first().selectOption("dismiss")
  await field(dialog(p), "reason").fill("承运人已收回通知")
  await save(p, "确认办理")
  await expect(p.locator(".chg-case h1")).toContainText("已归档")
  await expect(p.locator(".chg-case")).toContainText("承运人已收回通知")
  await button(p, "处理来件").click()
  await field(dialog(p), "reason").fill("再次确认")
  await save(p, "确认办理")
  await expect(p.locator(".chg-case h1")).toContainText("待核对")
  await expect(p.locator(".chg-log")).toContainText("邮件误分")
})
