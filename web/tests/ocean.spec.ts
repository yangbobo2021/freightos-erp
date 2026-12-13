// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, field, dialog, open, fill, save, fit, lookup, unique, colleague } from "./support"
import { day } from "../src/labels"

test("combine two shipments for co-loading and record a carrier reply before booking", async ({
  page: p,
  add,
}) => {
  const token = unique()
  const customer = await add("customers", { name: "Harbor " + token })
  const partner = await add("customers", { name: "Horizon " + token })
  const lane = { origin: "CNSHA", destination: "DEHAM" }
  const vessel = await add("consols", {
    ...lane,
    mbl: "T-" + token,
    vessel: "Beacon " + token,
    voyage: token,
    carrier: "Port " + token,
    etd: day(3),
    eta: day(12),
    cutoff: day(1),
  })
  for (const n of [4, 6]) {
    await add("shipments", {
      ...lane,
      quantity: 1,
      hbl: "H-" + token + n,
      customer: customer.id,
      goods: "Lights",
      packages: n,
      weight: 50 * n,
      volume: n,
      equipment: "LCL",
      ready_on: day(),
      consignee: "Receiver",
      shipper: "Sending",
    })
  }
  await p.goto("/work/ocean-bookings")
  await open(p, "新建海运订舱", {
    service_ref: "S" + token,
    max_weight: "1000",
    max_volume: "10",
    shipper: "A",
    consignee: "B",
    terms: "Request",
  })
  await lookup(p, "consol", vessel.number)
  await field(dialog(p), "relation").selectOption("outbound")
  await field(dialog(p), "service").selectOption("lcl")
  await lookup(p, "partner", partner.number)
  await lookup(p, "customer", customer.number)
  await save(p, "保存")
  await open(p, "智能预配")
  await button(dialog(p), "查看方案").click()
  await expect(dialog(p)).toContainText("500 kg")
  await button(dialog(p), "核对方案").first().click()
  await expect(field(dialog(p), "items-1-shipment")).toBeVisible()
  await fill(dialog(p), { evidence: "Consolidation order" })
  await save(p)
  await expect(p.locator(".work-block").filter({ hasText: "已关联单票" })).toContainText("Lights")
  await open(p, "登记订舱申请", { at: day(-1) + "T10:00", evidence: "Request receipt" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待回执")
  const booking = p.url()
  const ref = (await p.locator("h1").innerText()).replace("待回执", "").trim()
  await p.goto("/studio")
  await p.getByLabel("待办范围").selectOption("mine")
  await p.getByRole("searchbox", { name: "搜索业务待办" }).fill(ref)
  await p
    .getByRole("button", { name: /核对订舱回执/ })
    .filter({ hasText: ref })
    .click()
  await expect(p).toHaveURL(booking)
  await open(p, "登记订舱回执", {
    reference: "BK" + token,
    at: day(-1) + "T12:00",
    evidence: "Accepted",
  })
  await field(dialog(p), "reply").selectOption("accept")
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已确认")
  await p.locator(".work-block").filter({ hasText: "已关联单票" }).getByRole("link").first().click()
  await expect(p.locator(".affiliated")).toContainText("海运订舱")
  await expect(p.locator("main")).toContainText("BK" + token)
  await fit(p)
})
test("process an FCL loading list, verified mass, carrier and terminal receipts", async ({
  page: p,
  browser,
  add,
}) => {
  const code = unique()
  const lane = { origin: "CNSHA", destination: "DEHAM" }
  const customer = await add("customers", { name: "Woods " + code })
  const vessel = await add("consols", {
    ...lane,
    carrier: "Line",
    vessel: "Box",
    voyage: code,
    etd: day(1),
    eta: day(9),
    mbl: "MBL-" + code,
  })
  const j = await add("shipments", {
    ...lane,
    quantity: 1,
    equipment: "20GP",
    customer: customer.id,
    goods: "Desks",
    packages: 6,
    weight: "300",
    volume: 6,
    hbl: "HBL-" + code,
    ready_on: day(-2),
  })
  const service = await add("work/ocean-bookings/0/new", {
    consol: vessel.id,
    service_ref: "Service-" + code,
    service: "fcl",
    equipment: "20GP",
    max_weight: "1000",
    max_volume: "20",
    shipper: "Shipper",
    consignee: "Office",
    terms: "Order",
  })
  const path = service.link.slice(1)
  await add(path + "/attach", { items: [{ shipment: j.id }], evidence: "Assigned" }, 1)
  await add(path + "/request", { at: day(-2) + "T06:00:00+08:00", evidence: "Request" }, 2)
  await add(
    path + "/reply",
    { at: day(-2) + "T07:00:00+08:00", reply: "accept", reference: "ACK-" + code, evidence: "Receipt" },
    3,
  )
  await p.goto(service.link)
  await open(p, "接收箱或批次", {
    code: "CSQU3054383",
    tare: "2200",
    gross_limit: "29000",
    cube_limit: "28",
    at: day(-1) + "T07:00",
    evidence: "EIR",
  })
  await field(dialog(p), "part").selectOption({ index: 1 })
  await save(p)
  await expect(p.locator("h1")).toContainText("CSQU3054383")
  await open(p, "建议分装")
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText("6 pcs")
  await button(dialog(p), "核对方案").click()
  await fill(dialog(p), { at: day(-1) + "T08:00", evidence: "Loader" })
  await save(p)
  await open(p, "完成封装", { at: day(-1) + "T09:00", seal: "SC1", evidence: "Closed" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已封装")
  await open(p, "登记核实总重", {
    kg: "2500",
    measured: day(-1) + "T10:00",
    signed_by: "Signatory",
    provider: "Reviewer A",
    authorization: "Source",
    evidence: "Signed VGM",
  })
  await field(dialog(p), "method").selectOption("sum")
  await save(p)
  await open(p, "核对总重回执", {
    carrier_ref: "C1",
    terminal_ref: "T1",
    carrier_at: day(-1) + "T11:00",
    terminal_at: day(-1) + "T12:00",
  })
  await save(p)
  await expect(p.locator(".work-facts")).toContainText("已收回执")
  await open(p, "登记进场", { station: "Terminal", at: day(-1) + "T13:00", evidence: "Gate receipt" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已进场")
  await p.setViewportSize({ width: 390, height: 850 })
  await fit(p)
  await expect(p.locator(".work-block").filter({ hasText: "核实总重与报送记录" })).toContainText("2500")
  await p.goto(service.link)
  await open(p, "比对单证与实装")
  await field(dialog(p), "scope").selectOption("master")
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText("Desks")
  await button(dialog(p), "核对方案").click()
  await expect(field(dialog(p), "clauses")).toHaveValue("Desks")
  await field(dialog(p), "kind").selectOption("electronic")
  await field(dialog(p), "freight").selectOption("prepaid")
  await fill(dialog(p), { notify: "Notify Corp", provider: "Test eBL", evidence: "Authority" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待确认资料")
  await expect(p.locator(".work-block").filter({ hasText: "实装申报底稿" })).toContainText("CSQU3054383")
  await open(p, "核对报送或预报", { at: day(-1) + "T14:00", reference: "SI-1", evidence: "Sent" })
  await field(dialog(p), "flow").selectOption("send")
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待核稿")
  await fit(p)
  const lead = await colleague(browser, add, "manager")
  try {
    await lead.goto(p.url())
    await open(lead, "复核运输单据", {
      at: day(-1) + "T15:00",
      reference: "Proof",
      evidence: "Receipt verified",
    })
    await field(dialog(lead), "decision").selectOption("approve")
    await save(lead)
    await expect(lead.locator("h1 .badge")).toHaveText("待签发凭据")
    await expect(lead.locator(".work-block").filter({ hasText: "签发与流转轨迹" })).toContainText(
      "Test eBL",
    )
  } finally {
    await lead.close()
  }
})

test("plan co-loading from an ocean job and check additions before creating the master", async ({
  page: p,
  add,
}) => {
  const token = unique()
  const customer = await add("customers", { name: "Booking " + token })
  const lane = {
    origin: "CNSHA",
    destination: "NLRTM",
    customer: customer.id,
    equipment: "LCL",
    quantity: 1,
    packages: 10,
    weight: 450,
    volume: 5,
    goods: "Notebooks",
    ready_on: day(),
  }
  const seed = await add("shipments", { ...lane, hbl: "HO-" + token, reference: "REF-" + token })
  const other = await add("shipments", { ...lane, hbl: "HT-" + token })
  await p.goto("/shipments/" + seed.id)
  await open(p, "从委托预配", {
    vessel: "Dolomite",
    voyage: "BK2",
    carrier: "Line 2",
    cutoff: day(2),
    etd: day(3),
    eta: day(20),
    max_weight: "2500",
    max_volume: "12",
  })
  await field(dialog(p), "container").selectOption("20GP")
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toHaveCount(2)
  await expect(p.locator(".work-choice").first()).toContainText(seed.number)
  await expect(p.locator(".work-choice").first()).toContainText(other.number)
  await expect(p.locator(".work-choice").last()).not.toContainText(other.number)
  await button(dialog(p), "核对方案").first().click()
  await expect(field(dialog(p), "service_ref")).toHaveValue("REF-" + token)
  await fill(dialog(p), { shipper: "Sun", consignee: "Moon", evidence: "Instructions" })
  await save(p)
  await expect(p).toHaveURL(/\/work\/ocean-bookings\/\d+$/)
  await expect(p.locator("h1 .badge")).toHaveText("预配中")
  const chosen = p.locator(".work-block").filter({ hasText: "已关联单票" })
  await expect(chosen).toContainText(other.number)
  await expect(chosen).toContainText(seed.number)
  await expect(button(p, "登记订舱申请")).toBeVisible()
  const bookingUrl = p.url()
  await p.setViewportSize({ width: 390, height: 844 })
  await p.locator('.work-facts a[href^="/consols/"]').first().click()
  await open(p, "船期变更", {
    notice: "New vessel: Jade\nNew voyage: R1\nNew voyage: R2\nInternal message",
  })
  await dialog(p).getByText("人工核对船名、航次或日期", { exact: true }).click()
  await field(dialog(p), "voyage").fill("JR-2")
  await button(dialog(p), "预览影响").click()
  await expect(dialog(p).locator(".schedule-diff")).toContainText("JR-2")
  await expect(dialog(p).locator(".schedule-impact details")).toHaveCount(2)
  await dialog(p).locator(".schedule-impact summary").first().click()
  await expect(dialog(p).locator(".schedule-impact .raw-text").first()).toContainText("Jade JR-2")
  await expect(dialog(p).locator(".schedule-impact .raw-text").first()).not.toContainText(
    "Internal message",
  )
  await fit(p)
  await button(p, "确认改期并创建任务").click()
  await expect(p.locator(".schedule-log")).toContainText("JR-2")
  await p.locator(".schedule-log .schedule-related a").click()
  await expect(p).toHaveURL(bookingUrl)
  await expect(p.locator(".work-facts")).toContainText("Jade · JR-2")
  await fit(p)
})
