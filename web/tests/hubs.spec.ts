// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  open,
  fill,
  save,
  fit,
  lookup,
  unique,
  button,
  dialog,
  field,
  colleague,
  printedPage,
} from "./support"

test("review onward transfers, release booked space and follow the job link", async ({
  page: p,
  add,
}) => {
  const key = unique()
  const customer = await add("customers", { name: "Connect " + key })
  const job = await add("shipments", {
    customer: customer.id,
    mode: "multimodal",
    direction: "transit",
    origin: "CNPVG",
    destination: "USJFK",
    equipment: "PALLET",
    quantity: 1,
    weight: "33",
    volume: "0.42",
    goods: "Lighting",
    packages: 9,
  })
  const station = async (place: string) =>
    await add("work/hub-stations/0/new", {
      agent: customer.id,
      place,
      name: "Terminal " + place,
      code: place + key,
      transfer: 40,
    })
  const a = await station("CNPVG"),
    b = await station("CNCAN"),
    c = await station("USJFK")
  const run = async (from: number, to: number, mode: string, time: number) =>
    await add("work/hub-runs/0/new", {
      start: from,
      end: to,
      mode,
      carrier: "Bridge",
      service: mode + key,
      capacity: 12,
      weight: "1000",
      volume: "9",
      depart: day(time) + "T08:00:00+08:00",
      arrive: day(time) + "T19:00:00+08:00",
    })
  await run(a.id, b.id, "road", 2)
  const last = await run(b.id, c.id, "air", 3)
  await p.goto("/work/hub-plans")
  await open(p, "智能选线", { ready: day(1) + "T19:00", deadline: day(4) + "T08:00" })
  await lookup(p, "shipment", job.number)
  await button(dialog(p), "查看方案").click()
  await expect(dialog(p)).toContainText("air" + key)
  await button(dialog(p), "核对方案").first().click()
  await fill(dialog(p), { evidence: "Confirmed" })
  await save(p, "保存")
  await expect(p.locator("h1 .badge")).toHaveText("已配载")
  const plan = p.url()
  await p
    .getByText("air" + key, { exact: true })
    .first()
    .click()
  await expect(p).toHaveURL(new RegExp(last.link + "$"))
  await expect(p.locator("main")).toContainText(job.number)
  await p.setViewportSize({ width: 390, height: 844 })
  await fit(p)
  await p.goto(plan)
  await expect(p.locator("h1 .badge")).toHaveText("已配载")
  await fit(p)
  await open(p, "撤销预留", { evidence: "Moved by shipper" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("作废")
  await p.getByText(job.number, { exact: true }).first().click()
  await expect(p).toHaveURL(new RegExp("/shipments/" + job.id + "$"))
})

test("receive hub freight and independently approve the agent clearing", async ({
  page: p,
  browser,
  add,
}) => {
  test.slow()
  const key = unique()
  const client = await add("customers", { name: "Consignee " + key })
  const agent = await add("customers", { name: "Transfer " + key })
  const when = (hour: string) => day(-3) + "T" + hour + ":00:00+08:00"
  const lane = { origin: "CNSHA", destination: "CNCAN", direction: "domestic", mode: "road" }
  const master = await add("consols", {
    ...lane,
    carrier: "Connect",
    vessel: "Van",
    voyage: "LR",
    mbl: "L" + key,
    etd: day(-3),
    eta: day(-3),
  })
  const job = await add("shipments", {
    ...lane,
    customer: client.id,
    consol: master.id,
    equipment: "LTL",
    quantity: 1,
    weight: "88",
    volume: "1.2",
    packages: 4,
    direct: true,
    booking: "R-" + key,
    goods: "Fittings",
  })
  const station = async (place: string) =>
    await add("work/hub-stations/0/new", {
      agent: agent.id,
      place,
      code: place + key,
      name: place + " hub",
    })
  const a = await station(lane.origin),
    b = await station(lane.destination)
  const run = await add("work/hub-runs/0/new", {
    start: a.id,
    end: b.id,
    mode: "road",
    carrier: "Truck",
    service: key,
    depart: when("09"),
    arrive: when("16"),
    capacity: 100,
    weight: "200",
    volume: "100",
  })
  const plan = await add("work/hub-plans/0/new", {
    shipment: job.id,
    ready: when("08"),
    route: [{ run: run.id }],
    evidence: "Approved",
  })
  let version = 2
  for (const stage of ["booked", "loaded", "departed"])
    await add(
      "shipments/" + job.id + "/advance",
      { stage, occurred_on: day(-3), evidence: "Ref " + key },
      version++,
    )
  await p.goto(run.link)
  await open(p, "整班启运", { sent_at: day(-3) + "T09:30", evidence: "Collected" })
  await save(p)
  await open(p, "到站签收", {
    received_at: day(-3) + "T16:00",
    mark: key,
    packages: "4",
    evidence: "All received",
  })
  await lookup(p, "passage", job.number)
  await save(p)
  await expect(p.locator("main")).toContainText("All received")
  await open(p, "分票结收", { evidence: "OK" })
  await lookup(p, "passage", job.number)
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("交接完毕")
  const terms = await add("work/hub-terms/0/new", {
    ...lane,
    label: "CL" + key,
    valid: day(-10),
    expiry: day(3),
    currency: "USD",
    partners: [{ agent: agent.id, points: 3000 }],
    rates: [
      { name: "Freight service", account: "income", basis: "job", rate: "560" },
      { name: "Handling", provider: agent.id, account: "pool", basis: "unit", rate: "15" },
    ],
    evidence: "Agreement",
  })
  const peer = await colleague(browser, add, "manager")
  try {
    async function review(path: string, action: string, status: string) {
      await peer.goto(path)
      await open(peer, action, { evidence: "Signed approval" })
      await field(dialog(peer), "decision").selectOption("approve")
      await save(peer)
      await expect(peer.locator("h1 .badge")).toHaveText(status)
    }
    await review(terms.link, "复核协议", "已生效")
    await p.goto("/work/hub-clearing")
    await open(p, "测算分润")
    await lookup(p, "terms", terms.number)
    await lookup(p, "plan", plan.number)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("350.00")
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), { reference: "REV" + key, bill_on: day(), due: day(9), evidence: "Audited" })
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    await review(p.url(), "复核分润", "已出账")
    await p.reload()
    await expect(p.locator("h1 .badge")).toHaveText("已出账")
    await expect(p.locator("main")).toContainText("210.00")
    await open(p, "调整分润", { "targets-0-amount": "160" })
    await lookup(p, "targets-0-agent", agent.number)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("340.00")
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), {
      reference: "DIFF" + key,
      bill_on: day(),
      due: day(8),
      evidence: "Extra help",
    })
    await save(p)
    await expect(p.locator("main")).toContainText("调整待复核")
    const pending = new URL(p.url()).pathname
    await peer.goto("/periods")
    const blocked = peer.locator('.jr-blockers a[href="' + pending + '"]')
    await expect(blocked).toContainText("分润制单")
    await blocked.click()
    await expect(peer.locator("main")).toContainText("调整待复核")
    await review(p.url(), "复核差额", "已出账")
    await expect(peer.locator("main")).toContainText("340.00")
    const source = peer.url()
    const bills = peer.locator('main a[href^="/bills/"]')
    await expect(bills).toHaveCount(3)
    const original = await bills.nth(1).getAttribute("href")
    const adjustment = await bills.nth(2).getAttribute("href")
    const clientBill = await bills.nth(0).getAttribute("href")
    await bills.nth(1).click()
    await expect(peer.locator(".bill-facts")).toContainText("USD 210.00")
    await expect(button(peer, "申请更正")).toHaveCount(0)
    await peer.getByLabel("打印语言").selectOption("en")
    const copy = await printedPage(peer)
    expect(copy).toContain("Hub settlement")
    expect(copy).toContain("Transfer " + key)
    expect(copy).toContain("USD 210.00")
    expect(copy).not.toMatch(/Consignee|560\.00|350\.00|340\.00|Signed approval|Audited|Extra help/)
    await open(peer, "登记异议", { evidence: "Hub dispute", reason: "Receipt check" })
    await save(peer, "确认记录")
    await expect(peer.locator(".bill-tag")).toHaveText("有异议")
    await expect(button(peer, "按账单核销")).toHaveCount(0)
    await peer.getByRole("link", { name: /核对分润/ }).click()
    await expect(peer).toHaveURL(source)
    await expect(
      peer.locator("tr").filter({ has: peer.locator('a[href="' + original + '"]') }),
    ).toContainText("有异议")
    await peer.goto(adjustment!)
    await expect(peer.locator(".bill-facts")).toContainText("USD 10.00")
    await peer.getByLabel("打印语言").selectOption("en")
    const change = await printedPage(peer)
    expect(change).toContain("Hub adjustment")
    expect(change).toContain("USD 10.00")
    expect(change).not.toMatch(/210\.00|340\.00|Extra help|Consignee/)
    await p.goto(source)
    await open(p, "撤回最近调整", { evidence: "Correct the handling fee" })
    await save(p)
    await expect(p.locator("main")).toContainText("整批冲销待复核")
    await peer.reload()
    await expect(peer.locator(".bill-tag")).toHaveText("更正待审")
    await expect(button(peer, "批准更正")).toHaveCount(0)
    await review(source, "处理整批冲销", "已出账")
    await expect(peer.locator("main")).toContainText("已冲销")
    await peer.goto(original!)
    await open(peer, "解决异议", { evidence: "Scanned receipt", reason: "Agreed" })
    await save(peer, "确认记录")
    await open(peer, "按账单核销", { amount: "160", reference: "Part-" + key })
    await button(dialog(peer), "核对分配").click()
    await save(peer, "确认核销")
    await expect(peer).toHaveURL(/\/remittances\/\d+$/)
    await peer.goto(source)
    await expect(
      peer.locator("tr").filter({ has: peer.locator('a[href="' + original + '"]') }),
    ).toContainText("50.00")
    await peer.goto(clientBill!)
    await peer.getByLabel("打印语言").selectOption("en")
    const ar = await printedPage(peer)
    expect(ar).toContain("Consignee " + key)
    expect(ar).toContain("USD 560.00")
    expect(ar).not.toMatch(/Transfer |210\.00|340\.00|350\.00|Signed approval/)

    await peer.goto(original!)
    await button(peer, "研判账单").click()
    await expect(peer.locator(".ledger-gateway")).toContainText("应付 USD 50.00")
    await expect(button(peer, "准备付款申请")).toBeVisible()
    const priorDecision = peer.url()
    await p.goto(source)
    await open(p, "调整分润", { "targets-0-amount": "140" })
    await lookup(p, "targets-0-agent", agent.number)
    await button(dialog(p), "查看方案").click()
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), {
      reference: "SMALLER" + key,
      bill_on: day(),
      due: day(8),
      evidence: "Rate correction",
    })
    await save(p)
    await expect(p.locator("main")).toContainText("调整待复核")
    async function recheck(address: string) {
      await peer.goto(address)
      await expect(peer.locator(".change-check")).toContainText("原方案已失效")
      await open(peer, "按最新依据重算", { reason: "核实分润变动后的原账与差额" })
      await save(peer, "按最新依据重算")
      await expect(peer).not.toHaveURL(address)
    }
    await recheck(priorDecision)
    await expect(peer.locator(".ledger-gateway")).toContainText("待核差额，未入账")
    await expect(button(peer, "准备付款申请")).toHaveCount(0)
    const duringReview = peer.url()
    await review(source, "复核差额", "已出账")
    await recheck(duringReview)
    await expect(peer.locator(".ledger-explain")).toContainText("同一分润中既有应收又有应付")
    await expect(peer.locator(".ledger-gateway")).toContainText("应收 USD 10.00 · 应付 USD 50.00")
    await expect(button(peer, "准备付款申请")).toHaveCount(0)
    await peer.locator(".ledger-gateway summary").click()
    await expect(peer.locator(".ledger-gateway details a")).toHaveCount(2)
    await peer.setViewportSize({ width: 375, height: 780 })
    await fit(peer)
  } finally {
    await peer.close()
  }
})
