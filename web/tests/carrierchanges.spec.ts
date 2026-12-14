// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, field, dialog, fit, save, currentRecord, unique, colleague } from "./support"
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
  // Use a single clock for the itinerary and the notice, including across a minute boundary.
  const epoch = Date.parse(utc(0))
  const stamp = (hours: number) =>
    new Date(epoch + 3_600_000 * hours).toISOString().replace(".000Z", "Z")
  const flight = (code: string, origin: string, destination: string, a: number, b: number) =>
    add("work/flights/0/new", {
      code,
      origin,
      destination,
      carrier: shipment.carrier,
      aircraft: "A330",
      cutoff: stamp(a - 1),
      depart: stamp(a),
      arrive: stamp(b),
      reference: "Carrier agreement",
      weight: "180",
      volume: "3.7",
      pieces: 9,
    })
  const first = await flight("NT736", "PVG", "DOH", 12, 20)
  const second = await flight("NT737", "DOH", "FRA", 23, 31)
  const alternative = await flight("NT738", "DOH", "FRA", 28, 36)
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
  const later = stamp(22)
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
  await p.locator("a[href='/flight-recovery/" + first.id + "']").click()
  await expect(p.locator(".ar-pick")).toContainText(booking.number)
  await p.locator(".ar-pick summary").first().click()
  await expect(p.locator(".ar-schedule")).toHaveCount(2)
  await fit(p)
  await button(p, "计算联合方案 · 1").click()
  await expect(p.locator(".ar-leg").nth(0)).toContainText("沿用舱位")
  await expect(p.locator(".ar-leg").nth(1)).toContainText("NT738")
  await expect(p.locator(".ar-capacity")).toHaveCount(2)
  await fit(p)
  await expect(button(p, "确认办理 · 0")).toBeDisabled()
  await field(p, "select-" + booking.id).check()
  await field(p, "evidence-" + booking.id).fill("Carrier reply NT738")
  await field(p, "checked").check()
  await button(p, "确认办理 · 1").click()
  await expect(p.locator(".ar-approval")).toContainText("Carrier reply NT738")
  const revised = (await currentRecord(p, booking.link)).content.extra
  expect(revised.review).toBe(false)
  expect(revised.segments[0].flight).toBe(first.id)
  expect(revised.segments[1].flight).toBe(alternative.id)
  await fit(p)
  await p.getByRole("link", { name: "查看剩余待办" }).click()
  await expect(p.locator(".ar-history")).toHaveCount(1)
  await expect(p.locator(".ar-pick")).toHaveCount(0)
  await p.locator(".ar-history").click()
  await expect(p.locator(".ar-approval")).toContainText("已改配")
  await p.goto(url)
  await expect(p.locator(".chg-follow")).toContainText("已结束")
  expect((await currentRecord(p, url)).actions[0].result.tasks[0].completed_at).toBeTruthy()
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

test("Dispatch must recalculate shared space after a capacity change and can confirm just one booking", async ({
  page: p,
  add,
  browser,
}) => {
  const id = unique(),
    carrier = "Dawn " + id
  const customer = await add("customers", { name: "Porcelain " + id })
  const lane = { origin: "CNPVG", destination: "DEFRA", mode: "air", direction: "export" }
  const master = await add("consols", {
    ...lane,
    carrier,
    vessel: "A350",
    voyage: "DW209",
    mbl: "924-12345675",
    etd: day(1),
    eta: day(2),
  })
  const freight = { weight: "80.1", volume: "0.6" }
  for (const prefix of ["DA", "DB"])
    await add("shipments", {
      ...lane,
      ...freight,
      customer: customer.id,
      goods: "Hardware",
      packages: 4,
      shipper: "Lake",
      consignee: "River",
      quantity: 1,
      equipment: "LOOSE",
      hbl: prefix + id,
      consol: master.id,
    })
  const group = { pieces: 8, weight: "160.2", volume: "1.2" }
  const file = await add("work/air-files/0/new", {
    ...group,
    consol: master.id,
    prealert: "Two bookings",
    origin_agent: "PVG",
    destination_agent: "FRA",
  })
  const service = (code: string, h: number) =>
    add("work/flights/0/new", {
      ...group,
      origin: "PVG",
      destination: "FRA",
      carrier,
      code,
      aircraft: "A350",
      reference: "Signed allotment",
      cutoff: utc(h - 2),
      depart: utc(h),
      arrive: utc(h + 11),
    })
  const first = await service("DW209", 13)
  const spare = await service("DW221", 18)
  const bookings: Awaited<ReturnType<typeof add>>[] = []
  for (let i = 0; i < 2; i++) {
    const current = await currentRecord(p, file.link)
    const house = current.content.extra.houses[i]
    bookings.push(
      await add(
        file.link.slice(1) + "/request",
        {
          allocations: [{ house: String(house.id), pieces: 4, ...freight }],
          flights: [{ flight: first.id }],
          request_ref: "REQ-" + id + "-" + i,
        },
        current.version,
      ),
    )
  }
  const version = (await currentRecord(p, first.link)).version
  const action = first.link.slice(1)
  const cancel = (await add(
    action + "/impact",
    { operation: "cancel", evidence: "Cancellation mail" },
    version,
  )) as unknown as { preview: { options: { values: object }[] } }
  await add(action + "/apply", cancel.preview.options[0].values, version)
  const office = await colleague(browser, add, "dispatch")
  try {
    await office.goto(first.link)
    await button(office, "EN").click()
    await office.locator("a[href='/flight-recovery/" + first.id + "']").click()
    await button(office, "Compare shared space · 2").click()
    await expect(office.locator(".ar-leg")).toHaveCount(2)
    await expect(office.locator(".ar-summary")).toContainText("Asia/Shanghai")
    const choose = async () => {
      await field(office, "select-" + bookings[0].id).check()
      await field(office, "evidence-" + bookings[0].id).fill("Airline request noted · DW221")
      await field(office, "checked").check()
      await button(office, "Apply changes · 1").click()
    }
    await add(
      spare.link.slice(1) + "/capacity",
      { ...group, pieces: 9, evidence: "Updated capacity" },
      (await currentRecord(p, spare.link)).version,
    )
    await choose()
    await expect(office.locator(".ar-criteria [role=alert]")).toBeVisible()
    for (const b of bookings) expect((await currentRecord(p, b.link)).content.extra.review).toBe(true)
    await button(office, "Refresh to start over").click()
    await button(office, "Compare shared space · 2").click()
    await choose()
    await expect(office.locator(".ar-approval").nth(1)).toContainText("Outside this confirmation")
    await expect(office.locator(".ar-criteria")).toContainText("Processed · 1 / 2")
    await fit(office)
    const revised = (await currentRecord(p, bookings[0].link)).content.extra
    expect(revised.segments[0].flight).toBe(spare.id)
    expect(revised.state).toBe("requested")
    expect((await currentRecord(p, bookings[1].link)).content.extra.review).toBe(true)
    await office.getByRole("link", { name: "Remaining reviews" }).click()
    await expect(office.locator(".ar-pick")).toHaveCount(1)
    await expect(office.locator(".ar-pick")).toContainText(bookings[1].number)
  } finally {
    await office.close()
  }
})

test("Carrier fields resembling internal codes keep the original notice, while explicit lookups stay local", async ({
  page: p,
  add,
}) => {
  void add
  await p.goto("/")
  const goal = field(p, "instruction")
  const selected = p.locator(".goal-kind option:checked")
  for (const [source, mode] of [
    ["MBL: MBL-E7358246\nVessel: Box\nVoyage: E7358246\nATD CNSHA: 2026-12-01T18:00+08:00", "ocean"],
    ["航次：Ｅ０００００１２\n主提单：BI1234567\n实际到港 DEHAM：2026-12-04T10:00+01:00", "ocean"],
    ["HAWB: SR12345678\nFlight NT736 PVG-DOH\nRevised ETA: 2026-12-07T20:00Z", "air"],
    ["分运单号 E2345678\n航班 NT737 改期", "air"],
  ]) {
    await goal.fill(source)
    await expect(selected).toContainText("承运改期或回执")
    await button(p.locator(".plan-box"), "核对通知").click()
    await expect(field(dialog(p), "mode")).toHaveValue(mode)
    await expect(field(dialog(p), "body")).toHaveValue(source)
    await p.keyboard.press("Escape")
    await expect(dialog(p)).not.toBeVisible()
  }
  for (const [source, label] of [
    ["E7358246", "来件方案"],
    ["跟进 S1234567 航班延误", "单票跟进"],
    ["SR12345678 航班改期", "核对工单与补件"],
    ["BI12345678 航班延误", "核对账单"],
    ["航班 NT736 改期了吗？", "查询业务"],
    ["MBL: MBL-E7358246\nVessel: Box\n查询到港时间？", "查询运输"],
  ]) {
    await goal.fill(source)
    await expect(selected).toContainText(label)
  }
})
