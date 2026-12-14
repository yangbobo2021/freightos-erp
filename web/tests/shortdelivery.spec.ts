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
import { portal } from "./client"

test("Transit and cross-trade share a truck, split to air and rail and deliver only the authorized outturn", async ({
  page: p,
  add,
  browser,
}) => {
  const key = unique(),
    booked = day(-3)
  const clock = (hour: number) => booked + "T" + String(hour).padStart(2, "0") + ":00"
  const at = (hour: number) => clock(hour) + ":00+08:00"
  const customer = await add("customers", { name: "Maple fixtures " + key })
  const partner = await add("customers", { name: "North Sea relay " + key })
  const station = async (place: string) =>
    await add("work/hub-stations/0/new", {
      agent: partner.id,
      place,
      code: place + key,
      name: place + " transfer point",
      transfer: 45,
    })
  const a = await station("BEANR"),
    b = await station("NLAMS"),
    c = await station("DEHAM")
  async function run(mode: string, from: number, to: number, start: number, end: number) {
    return await add("work/hub-runs/0/new", {
      start: from,
      end: to,
      mode,
      carrier: "Channel " + key,
      service: mode + key,
      capacity: 30,
      weight: "950",
      volume: "15",
      depart: at(start),
      arrive: at(end),
    })
  }
  const truck = await run("road", a.id, b.id, 5, 9)
  const flight = await run("air", b.id, c.id, 14, 16)
  const rail = await run("rail", b.id, c.id, 11, 19)
  async function create(direction: string, next: number) {
    const lane = { mode: "multimodal", origin: "BEANR", destination: "DEHAM", direction }
    const master = await add("consols", {
      ...lane,
      carrier: "North Sea Express",
      vessel: "Connections",
      voyage: key,
      mbl: direction + key,
      etd: booked,
      eta: booked,
    })
    const job = await add("shipments", {
      ...lane,
      customer: customer.id,
      consol: master.id,
      booking: "Route " + key,
      goods: "Light fittings",
      packages: 10,
      quantity: 1,
      weight: "147",
      volume: "1.4",
      equipment: "PALLET",
      hbl: direction + "-" + key,
    })
    const plan = await add("work/hub-plans/0/new", {
      shipment: job.id,
      ready: at(3),
      route: [{ run: truck.id }, { run: next }],
      evidence: "Confirmed network booking",
    })
    return { job, plan, url: "/shipments/" + job.id }
  }
  const x = await create("cross_trade", flight.id)
  const y = await create("transit", rail.id)
  async function act(path: string, action: string, data: object) {
    const version = (await currentRecord(p, path)).version
    return await add(path.slice(1) + "/" + action, data, version)
  }
  async function advance(path: string, ...stages: string[]) {
    for (const stage of stages)
      await act(path, "advance", { stage, occurred_on: booked, evidence: stage + " proof " + key })
  }
  const proposal = (await add("work/carrier-orders/0/prepare", { shipment: x.job.id })) as unknown as {
    preview: { options: { title: string[]; values: object }[] }
  }
  const last = proposal.preview.options.find((o) => o.title[1] === "Final delivery")!
  const order = await add("work/carrier-orders/0/new", {
    ...last.values,
    carrier: "Harbour delivery",
    service: "Distribution",
    deliver: "Consignee warehouse",
    contact: "Desk 4",
    ready_at: at(17),
    collect_by: at(21),
    due_at: at(23),
    instructions: "ORIGINAL10",
  })
  await act(order.link, "send", { at: at(1), person: "Consignee carrier", evidence: "Sent by desk" })
  await act(order.link, "accept", { at: at(2), tracking: "L" + key, evidence: "Confirmed truck" })
  for (const item of [x, y]) await advance(item.url, "booked", "loaded", "cleared", "departed")
  async function depart(path: string, h: number) {
    await act(path, "dispatch", { sent_at: at(h), evidence: "Gate " + key })
  }
  async function check(path: string, job: number, pieces: number, h: number) {
    const passage = (await currentRecord(p, path)).content.extra.items.find(
      (line: { job: number }) => line.job === job,
    ).id
    await act(path, "receive", {
      passage,
      packages: pieces,
      mark: "Box " + job,
      received_at: at(h),
      damaged: 0,
      evidence: "Tally " + job,
    })
    await act(path, "close", { passage, evidence: "Tally checked" })
  }
  await depart(truck.link, 5)
  await check(truck.link, y.job.id, 10, 9)
  await p.goto(truck.link)
  await open(p, "到站签收", {
    received_at: clock(9),
    mark: "AMS " + key,
    packages: "9",
    note: "Missing carton 10",
    evidence: "Counted twice",
  })
  await lookup(p, "passage", x.job.number)
  await save(p)
  await open(p, "分票结收", { evidence: "Nine counted" })
  await lookup(p, "passage", x.job.number)
  await save(p)
  await p.goto(x.plan.link)
  await expect(p.locator("h1 .badge")).toHaveText("交接异常")
  await expect(p.locator("main")).toContainText("实收 9")
  await depart(rail.link, 11)
  await check(rail.link, y.job.id, 10, 19)
  await advance(y.url, "arrived", "released", "delivered")
  const intact = await currentRecord(p, y.url)
  expect(intact.stage).toBe("delivered")
  expect(intact.delivery_variance).toBeNull()
  const review = await colleague(browser, add, "manager")
  const g = await portal(browser, add, customer.id, ["track"], [x.job.id])
  try {
    await review.goto(x.plan.link)
    await open(review, "差异核准", {
      forwarded: "9",
      released: clock(10),
      evidence: "Continue with nine, trace carton 10",
    })
    await save(review)
    await depart(flight.link, 14)
    await check(flight.link, x.job.id, 9, 16)
    await advance(x.url, "arrived", "released")
    await g.goto("/client/jobs/" + x.job.id)
    await expect(g.locator("main")).toContainText("交付件数核实中")
    await expect(g.locator("main")).not.toContainText(y.job.number)
    await p.goto(order.link)
    await expect(button(p, "登记提货")).toHaveCount(0)
    await expect(p.locator("main")).toContainText("原委托暂不可用")
    await p.goto(x.url + "?tab=legs")
    await p.locator(".carriage-list a").filter({ hasText: "短少交付" }).click()
    const scope = p.url()
    await open(p, "核对交付范围", {
      weight: "132.8",
      volume: "1.25",
      goods: "Cartons 1 to 9",
      agreed_at: clock(17),
      customer: "PRIVATE client agreement",
      evidence: "Measured at HAM, claim reference COR-10",
    })
    await expect(field(dialog(p), "packages")).toHaveValue("9")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待核准")
    await review.goto(scope)
    await open(review, "独立核准", { at: clock(18), evidence: "Customer mandate verified" })
    await field(dialog(review), "decision").selectOption("approve")
    await save(review)
    await expect(review.locator("h1 .badge")).toHaveText("已核准")
    await p.setViewportSize({ width: 390, height: 844 })
    await p.reload()
    await expect(p.locator("main")).toContainText("132.800")
    await fit(p)
    await p.goto(x.url + "?tab=legs")
    const held = p.locator(".carriage-list a").filter({ hasText: order.number })
    await expect(held).toContainText("待更正委托")
    await expect(held).toContainText("原委托暂停")
    await held.click()
    await open(p, "更正交付范围", {
      person: "Amendment " + key,
      instructions: "Deliver cartons 1 to 9",
      at: clock(19),
      evidence: "Carrier confirmed scope, original charge maintained",
    })
    await save(p)
    await expect(p.locator("main")).toContainText("更正前记录")
    await expect(p.locator("main")).toContainText("ORIGINAL10")
    await open(p, "登记提货", { at: clock(20), person: "Handling agent", evidence: "Truck loaded" })
    await save(p)
    await open(p, "登记签收", {
      at: clock(22),
      person: "Customer",
      receipt: "POD-" + key,
      pieces: "9",
      evidence: "Received nine",
    })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已交接")
    await fit(p)
    await g.setViewportSize({ width: 375, height: 800 })
    await g.reload()
    const rows = g.locator(".ct-facts > div")
    await expect(rows.filter({ hasText: "委托件数" }).locator("dd")).toHaveText("10")
    await expect(rows.filter({ hasText: "实际签收件数" }).locator("dd")).toHaveText("9")
    await expect(g.locator("main")).not.toContainText("PRIVATE")
    await fit(g)
    await p.goto("/analytics?report=service&by=deliver&metric=signed_pieces&f_customer=" + customer.id)
    await expect(p.locator(".mt-records tbody tr")).toHaveCount(2)
    await expect(p.locator(".mt-kpis")).toContainText("实际签收件数")
    await button(p, "追问报表").click()
    const input = dialog(p).getByLabel("业务问题")
    await input.fill("最近30天实际签收件数按运输方式")
    await input.press("Enter")
    const answer = dialog(p).locator(".answer-basis").last()
    await expect(answer).toContainText(x.job.number)
    await expect(answer).not.toContainText(y.job.number)
    await expect(answer).not.toContainText("PRIVATE")
    await expect(answer.locator('a[href="' + order.link + '"]')).toHaveCount(1)
    await fit(p)
    await input.fill("最近30天缺签收件数票数")
    await input.press("Enter")
    await expect(answer).toContainText(y.job.number)
    await expect(answer).not.toContainText(x.job.number)
    await advance(x.url, "closed")
    expect((await currentRecord(p, x.url)).delivery_variance.state).toBe("delivered")
  } finally {
    await g.close()
    await review.close()
  }
})
