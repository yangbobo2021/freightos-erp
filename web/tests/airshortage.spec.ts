// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { direct } from "./air-direct"
import { day } from "../src/labels"
import {
  test,
  type Add,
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

async function importedBooks(p: Page, add: Add, flight: string, prefix: string) {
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
    voyage: flight,
    etd: date,
    eta: date,
    mbl: prefix + "-12345675",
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
    code: flight,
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
  async function act(path: string, cmd: string, data: object) {
    return await add(path.slice(1) + "/" + cmd, data, (await currentRecord(p, path)).version)
  }
  async function advance(stage: string, occurred_on = date) {
    await act(url, "advance", { stage, occurred_on, evidence: "Import record " + stage })
  }
  return { key, date, stamp, qty, customer, shipper, j, f, file, url, act, advance }
}

test("Replace a withdrawn shipper credential, reconcile an import shortage and release only verified pieces", async ({
  page: p,
  add,
  browser,
}) => {
  const { key, date, stamp, qty, customer, shipper, f, file, url, act, advance } = await importedBooks(
    p,
    add,
    "PN761",
    "943",
  )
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
    await p.goto(url)
    await button(p, "逐段核对交接").click()
    const audit = dialog(p)
    const counts = audit.locator(".at-summary")
    await expect(counts.locator("b")).toHaveText("11 件")
    await expect(counts.locator("dd")).toHaveText(["12", "10", "1", "0", "1", "0"])
    await expect(audit.locator(".at-issue")).toContainText("已核准未补回")
    await expect(audit.locator(".at-issue")).toContainText("已办结")
    await expect(audit.locator(".at-issue")).not.toContainText("待分派")
    await audit.locator(".at-issue summary").click()
    const entries = audit.locator(".at-issue li")
    await expect(entries.locator("b")).toHaveText([
      "实际补到 · 1 件",
      "提交未补回 · 1 件",
      "核准未补回 · 1 件",
    ])
    await expect(entries.locator("p")).toHaveText([
      "One more carton",
      "Airline final tracing report · Customer service handover",
      "Checked airline response",
    ])
    for (const record of [
      "943-12345675",
      "HB-" + key,
      "Accepted with current credential",
      "Received ten of twelve",
      "Eleven arrived, one under claim",
      "Breakdown receipt",
      "Released eleven",
    ])
      await expect(audit).toContainText(record)
    await expect(audit.locator(".at-tally")).toContainText("应到 12 · 实到 10")
    await fit(p)
    await expect.poll(() => audit.evaluate((n) => n.scrollWidth - n.clientWidth)).toBeLessThanOrEqual(1)
    await button(audit, "刷新凭据").click()
    await expect(counts.locator("b")).toHaveText("11 件")
    await audit.locator(".at-issue").getByRole("link", { name: /^AIH/ }).click()
    await expect(p.locator("h1 .badge")).toHaveText("已核准未补回")
    await expect(p.locator("main")).toContainText("One more carton")
  } finally {
    await m.close()
  }
})

test("Close an unrecovered import without a release or receipt, then reconcile service measures", async ({
  page: p,
  add,
  browser,
}) => {
  const { key, date, stamp, qty, j, f, file, url, act, advance } = await importedBooks(
    p,
    add,
    "PN764",
    "963",
  )
  const m = await colleague(browser, add, "manager")
  const next = (h: string) => day(-3) + "T" + h + ":00"
  try {
    const house = String((await currentRecord(p, file.link)).content.extra.houses[0].id)
    await act(file.link, "review", { house, evidence: "Reviewed house waybill" })
    const b = await act(file.link, "request", {
      allocations: [{ house, ...qty, pieces: 12 }],
      flights: [{ flight: f.id }],
      recorded: true,
      request_ref: "R-" + key,
      confirmation: "Confirmed",
    })
    await advance("booked")
    await act(b.link, "pack", { receipt: "Received twelve" })
    await act(b.link, "receive", { at: stamp("05"), evidence: "Carrier custody" })
    await act(b.link, "depart", { at: stamp("09"), evidence: "Uplift" })
    await advance("departed")
    await p.goto(b.link)
    await open(p, "航段到货理货", {
      at: date + "T21:00",
      "tallies-0-pieces": "0",
      evidence: "No books found",
    })
    await save(p)
    await p.getByRole("link", { name: /^AIH\d+/ }).click()
    await open(p, "核对未补回", {
      at: next("09"),
      pieces: "12",
      reply: "Airline trace final",
      evidence: "Reference 27",
    })
    await save(p)
    await m.goto(p.url())
    await open(m, "复核未补回", { at: next("10"), evidence: "Checked final status" })
    await field(dialog(m), "decision").selectOption("approve")
    await save(m)
    await act(b.link, "handover", { evidence: "Final tally" })
    await advance("arrived", day(-3))
    await act(file.link, "reconcile", { received: next("11") + ":00+08:00", evidence: "Zero received" })
    await p.goto(url)
    await p.getByRole("link", { name: "核对未交付处置" }).click()
    await p.setViewportSize({ width: 390, height: 844 })
    await open(p, "申请未交付结案", {
      agreed_at: next("12"),
      customer: "Letter 412",
      evidence: "Final claim outcome",
      authority: "Written disposition",
      accounts: "Reconciled by finance",
    })
    await save(p)
    await fit(p)
    await m.goto(p.url())
    await open(m, "复核未交付结案", {
      at: next("13"),
      evidence: "Confirmed disposition and account records",
    })
    await field(dialog(m), "decision").selectOption("approve")
    await save(m)
    await expect(m.locator("h1 .badge")).toHaveText("未交付结案")
    await p.goto(file.link)
    await expect(p.locator("h1 .badge")).toHaveText("已办结（含未交付）")
    await expect(button(p, "分单放货")).toHaveCount(0)
    await p.goto(url)
    await button(p, "逐段核对交接").click()
    const scope = dialog(p)
    await expect(scope.locator(".at-summary b")).toHaveText("0 件")
    await expect(scope.locator(".at-summary dd")).toHaveText(["12", "0", "0", "0", "12", "0"])
    await expect(scope.locator(".at-warning")).toHaveText("未交付结案，未放货")
    await expect(scope.locator(".at-tally")).toContainText("实到 0")
    await expect(scope).toContainText("No books found")
    await p.keyboard.press("Escape")
    await expect(button(p, "逐段核对交接")).toBeFocused()
    await p.goto(url + "?tab=charges")
    await expect(p.locator("main")).toContainText("未交付计费核对")
    await expect(p.locator("main")).not.toContainText("已签收")
    await fit(p)
    const current = await currentRecord(p, url)
    expect(current.itinerary).toEqual(["draft", "booked", "departed", "arrived", "undelivered"])
    await m.goto("/analytics?report=service&metric=undelivered&by=arrive&q=" + j.number)
    await expect(m.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("1")
    await button(m, "追问报表").click()
    const q = dialog(m).getByLabel("业务问题")
    await q.fill("近30天未交付结案票数")
    await q.press("Enter")
    await expect(dialog(m).locator(".answer-basis").last()).toContainText(j.number)
  } finally {
    await m.close()
  }
})

test("A direct master shows no destination tally until a receipt and follows its current air file", async ({
  page: p,
  add,
}) => {
  const { job, file } = await direct(add, "649", 7)
  await p.goto("/shipments/" + job.id)
  await button(p, "逐段核对交接").click()
  const q = dialog(p)
  await expect(q.locator(".at-title h3")).toHaveText("649-12345675")
  await expect(q.locator(".at-title")).toContainText("直单")
  await expect(q.locator(".at-title")).not.toContainText("HAWB")
  await expect(q.locator(".at-summary b")).toHaveText("— 件")
  await expect(q.locator(".at-summary dd")).toHaveText(["7", "—", "0", "0", "0", "7"])
  await expect(q.locator(".at-warning")).toContainText("待分配 7 件")
  await expect(q.locator(".at-booking")).toHaveCount(0)
  await expect(q.locator(".at-title a")).toHaveAttribute("href", file.link!)
  await q.locator(".at-title a").click()
  await expect(p).toHaveURL(file.link!)
  await expect(p.getByRole("heading", { level: 1, name: new RegExp("^" + file.number) })).toBeVisible()
})

test("Only a real uplift receipt resolves the review, and the next arrival check stays separate", async ({
  page: p,
  add,
}) => {
  const { key, qty, f, file, url, stamp, act, advance } = await importedBooks(p, add, "PN763", "948")
  const h = (await currentRecord(p, file.link)).content.extra.houses[0]
  await act(file.link, "review", { house: String(h.id), evidence: "Checked waybill" })
  const book = await act(file.link, "request", {
    allocations: [{ house: String(h.id), ...qty, pieces: 12 }],
    flights: [{ flight: f.id }],
    recorded: true,
    request_ref: "Slot " + key,
    confirmation: "Accepted",
  })
  await advance("booked")
  await act(book.link, "pack", { receipt: "Dock 6" })
  await act(book.link, "receive", { at: stamp("05"), evidence: "In custody" })
  await p.goto(url)
  const notice = p.locator(".house-flight .flight-proof")
  await expect(notice).toContainText("核对实际起飞凭据")
  await expect(notice).toContainText("FRA")
  await expect(notice.getByRole("link")).toHaveAttribute("href", book.link)
  await button(p, "规划跟进").click()
  await expect(p).toHaveURL(/\/studio\/\d+$/)
  await expect(p.locator("main")).toContainText("核对实际起飞凭据")
  await expect(p.locator("main")).toContainText("PN763")
  await open(p, "建立跟进任务")
  await save(p)
  const proof = p.locator(".effect-body>.effect-proof")
  await expect(proof).toContainText("原问题仍触发跟进条件")
  await act(book.link, "depart", { at: stamp("09"), evidence: "Airline letter" })
  await button(p, "更新成效依据").click()
  await expect(proof).toContainText("原问题目前未触发跟进条件")
  await p.setViewportSize({ width: 375, height: 782 })
  await p.goto(url)
  await expect(notice).toContainText("核对航段到达凭据")
  await expect(notice).toContainText("PVG")
  await expect(notice).toContainText("+0800")
  await fit(p)
  await notice.getByRole("link").click()
  await expect(p).toHaveURL(book.link)
  await expect(p.locator("main")).toContainText("PN763")
})

test("Plan only the selected overdue batch and avoid a silent switch when proof arrives", async ({
  page: p,
  add,
}) => {
  const { key, j, f, file, stamp, act, advance } = await importedBooks(p, add, "PN865", "949")
  const second = await add("work/flights/0/new", {
    weight: "130",
    volume: "1.2",
    pieces: 12,
    origin: "FRA",
    destination: "PVG",
    carrier: "Pine Air",
    code: "PN866",
    aircraft: "A330",
    cutoff: stamp("07"),
    depart: stamp("10"),
    arrive: stamp("22"),
    reference: "Later batch " + key,
  })
  const h = (await currentRecord(p, file.link)).content.extra.houses[0]
  await act(file.link, "review", { house: String(h.id), evidence: "Verified" })
  const bookings = []
  for (const flight of [f, second]) {
    bookings.push(
      await act(file.link, "request", {
        allocations: [{ house: String(h.id), pieces: 6, weight: "65", volume: "0.6" }],
        flights: [{ flight: flight.id }],
        recorded: true,
        request_ref: "Slot " + flight.id,
        confirmation: "Accepted " + flight.id,
      }),
    )
  }
  await advance("booked")
  const [early, later] = bookings
  const detail = p.locator(".agenda-detail")
  async function find(code: string) {
    await p.goto("/decisions?group=air&q=" + j.number + "%20" + code)
    await expect(p.locator(".agenda-row")).toHaveCount(1)
    await expect(detail).toContainText(code)
  }
  await find("PN866")
  await expect(detail.getByRole("link", { name: /核对航段/ })).toHaveAttribute("href", later.link)
  await button(detail, "规划跟进").click()
  await expect(p).toHaveURL(/\/studio\/\d+\?follow=air-proof-accept-\d+$/)
  const selected = p.locator(".plan-action-list [aria-pressed='true']")
  await expect(selected).toContainText("PN866")
  await expect(selected).not.toContainText("PN865")
  const existing = new URL(p.url())
  await find("PN865")
  await detail.getByRole("link", { name: /查看已有方案/ }).click()
  await expect(selected).toContainText("PN865")
  await expect(selected).not.toContainText("PN866")
  expect(new URL(p.url()).pathname).toBe(existing.pathname)
  await find("PN866")
  await detail.getByRole("link", { name: /查看已有方案/ }).click()
  await expect(selected).toContainText("PN866")
  await open(p, "修订并重算")
  await save(p)
  await expect(p).not.toHaveURL(existing.href)
  await expect(selected).toContainText("PN866")
  await expect(selected).not.toContainText("PN865")
  expect(new URL(p.url()).search).toBe(existing.search)
  await open(p, "建立跟进任务", { reason: "Confirm with the second handling station" })
  await save(p)
  await find("PN866")
  await expect(detail.getByRole("link", { name: /继续已有任务/ })).toBeVisible()
  await expect(button(detail, "规划跟进")).toHaveCount(0)
  await find("PN865")
  await expect(detail.getByRole("link", { name: /继续已有任务/ })).toHaveCount(0)
  await act(early.link, "pack", { receipt: "Pallet 1" })
  await act(early.link, "receive", { at: stamp("05"), evidence: "Received at station" })
  await button(detail, "规划跟进").click()
  await expect(p.getByRole("alert")).toContainText("该批次的跟进条件已变化")
  await expect(selected).toHaveCount(0)
  await expect(button(p, "建立跟进任务")).toHaveCount(0)
  await expect(p.locator(".plan-action-list")).toContainText("核对实际起飞凭据")
  await p.setViewportSize({ width: 375, height: 790 })
  await fit(p)
})
