// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  open,
  field,
  dialog,
  lookup,
  button,
  save,
  fit,
  unique,
  link,
  colleague,
  currentRecord,
} from "./support"
import { day } from "../src/labels"

test("receive an agent sea manifest, reconcile an existing job and trace delivery back to terminal dwell", async ({
  page: p,
  add,
  browser,
}) => {
  test.setTimeout(130000)
  const key = unique()
  const customer = await add("customers", { name: "Pine " + key })
  const agent = await add("customers", { name: "Elm " + key })
  const route = { origin: "CNSHA", destination: "DEHAM" }
  const job = await add("shipments", {
    ...route,
    direction: "import",
    customer: customer.id,
    direct: true,
    quantity: 1,
    equipment: "40HQ",
    shipper: "Grove",
    consignee: "Oak",
    goods: "Books",
    packages: 20,
    weight: 600,
    volume: 12,
  })
  await p.goto("/work/ocean-bookings")
  await open(p, "核对海运预报", {
    ...route,
    service_ref: "P-" + key,
    received: day(-3) + "T08:10",
    mbl: "MB-" + key,
    carrier: "Cedar",
    vessel: "Orion",
    voyage: "17E",
    etd: day(-17),
    eta: day(-2),
    shipper: "Grove",
    consignee: "Oak",
    pieces: "20",
    weight: "600",
    volume: "12",
    carrier_ref: "CX-" + key,
    at: day(-19) + "T09:00",
    confirmation: "Origin confirmed",
  })
  await lookup(p, "partner", agent.number)
  await field(dialog(p), "service").selectOption("fcl")
  const box = "XYQU9987311"
  const source = [
    "单票号,客户,运单类型,分单号,箱号或批次,箱型或批次类型,封志,件数,毛重,体积",
    [job.number, customer.number, "直单", "", box, "40HQ", "HM200", 20, 600, 12].join(","),
  ].join("\n")
  await field(dialog(p), "manifest").setInputFiles({
    name: "origin.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(source),
  })
  await expect(dialog(p)).toContainText("已读取")
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText(job.number)
  await expect(p.locator(".work-choice")).toContainText(box)
  await button(dialog(p), "核对方案").click()
  await field(dialog(p), "evidence").fill("Checked original file")
  await save(p)
  const booking = p.url()
  await expect(p.locator(".work-board")).toContainText("代理预报依据")
  await expect(button(p, "登记订舱申请")).toHaveCount(0)
  await p.setViewportSize({ width: 390, height: 850 })
  await fit(p)
  await link(p, box).click()
  await expect(p.locator(".work-board")).toContainText("预报待核")
  await expect(button(p, "登记核实总重")).toHaveCount(0)
  const boxURL = p.url()
  const confirmProgress = async (name: string, data: Record<string, string> = {}) => {
    await open(p, name, data)
    await button(dialog(p), "查看方案").click()
    await expect(p.locator(".work-choice")).toContainText(job.number)
    await button(dialog(p), "核对方案").click()
    await field(dialog(p), "evidence").fill("Manifest cross-check")
    await save(p)
  }
  await p.goto(booking)
  await confirmProgress("核对整票进度")
  await p.goto("/shipments/" + job.id)
  await expect(p.locator("h1 .badge")).toContainText("已预报")
  await p.goto(booking)
  await open(p, "核实上游装船", {
    at: day(-17) + "T11:00",
    station: "Terminal",
    evidence: "Origin loaded",
  })
  await expect(field(dialog(p), "units-0-seal")).toHaveValue("HM200")
  await save(p)
  await expect(p.locator(".work-board")).toContainText("已装船")
  await expect(button(p, "撤销未作业预报")).toHaveCount(0)
  await open(p, "比对单证与实装")
  await field(dialog(p), "scope").selectOption("master")
  await button(dialog(p), "查看方案").click()
  await button(dialog(p), "核对方案").click()
  await field(dialog(p), "kind").selectOption("waybill")
  await field(dialog(p), "freight").selectOption("prepaid")
  await field(dialog(p), "notify").fill("Oak")
  await field(dialog(p), "evidence").fill("Crosschecked")
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待确认资料")
  const waybill = p.url()
  await open(p, "核对报送或预报", { at: day(-3) + "T09:00", reference: "ADV-1", evidence: "Received" })
  await field(dialog(p), "flow").selectOption("receive")
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待核稿")
  const reviewer = await colleague(browser, add, "manager")
  try {
    await reviewer.goto(waybill)
    await open(reviewer, "复核运输单据", {
      at: day(-3) + "T09:10",
      reference: "Receipt-1",
      evidence: "Approved",
    })
    await field(dialog(reviewer), "decision").selectOption("approve")
    await save(reviewer)
    await expect(reviewer.locator("h1 .badge")).toHaveText("待签发凭据")
  } finally {
    await reviewer.close()
  }
  await p.reload()
  await open(p, "登记签发回执", {
    at: day(-3) + "T09:30",
    issued_at: day(-17) + "T16:00",
    signed_by: "Cedar agent",
    reference: "W-1",
    evidence: "Carrier signature",
  })
  await field(dialog(p), "clause").selectOption("board")
  await save(p)
  await p.goto(booking)
  // The house movement is on file before the carrier supplies its sailing log.
  const jobPath = "/shipments/" + job.id
  await add(
    jobPath.slice(1) + "/advance",
    { stage: "departed", occurred_on: day(-17), evidence: "Forwarder departure record" },
    (await currentRecord(p, jobPath)).version,
  )
  const report = "/analytics?report=sailings&by=eta&metric=arr_missing&q=MB-" + key
  const amount = p.locator(".mt-kpis [aria-pressed=true] b")
  const proof = dialog(p).locator(".answer-basis").last()
  const question = dialog(p).getByLabel("业务问题")
  const bookingLink = new URL(booking).pathname
  await p.goto(report)
  await expect(amount).toHaveText("1")
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
  await button(p, "追问报表").click()
  await question.fill("近30天海运船期逾期缺抵港回执，航次“17E”，按船名分组")
  await question.press("Enter")
  await expect(proof).toContainText("命中订舱 · 1 / 1")
  await expect(proof).toContainText("Orion · 17E")
  await expect(proof).toContainText("缺回执")
  await proof.locator('a[href="' + bookingLink + '"]').click()
  await expect(p).toHaveURL(booking)
  await confirmProgress("核对实际到港", { at: day(-2) + "T06:00", evidence: "Destination actual" })
  await expect(p.locator(".work-block").filter({ hasText: "实船动态" })).toContainText(
    "Destination actual",
  )
  await expect(p.locator(".work-board")).toContainText("已装船")
  await p.goto(boxURL)
  await open(p, "登记卸船", { at: day(-2) + "T07:00", station: "Quay", evidence: "Discharged" })
  await save(p)
  await p.goto("/shipments/" + job.id)
  await open(p, "登记放行", { occurred_on: day(-2), evidence: "Broker release" })
  await save(p)
  await p.goto(waybill)
  await open(p, "核对放货指令", {
    at: day(-2) + "T11:00",
    reference: "Release",
    evidence: "Original verified",
    authority: "Authority of Oak",
    order: "DO-" + key,
    valid_until: day(2) + "T12:00",
  })
  await save(p)
  await p.goto(boxURL)
  await open(p, "登记提离", {
    at: day(-1) + "T08:00",
    station: "Terminal gate",
    evidence: "Gate receipt",
  })
  await save(p)
  await open(p, "拆箱点收", {
    at: day(-1) + "T12:00",
    "items-0-discharge": "Tally",
    evidence: "No damage",
  })
  await save(p)
  await open(p, "确认还箱", { at: day(-1) + "T16:00", station: "Depot", evidence: "EIR-2" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已归还")
  await p.goto("/shipments/" + job.id)
  await open(p, "登记签收", { occurred_on: day(-1), evidence: "Oak signed" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已签收")
  await open(p, "结案", { occurred_on: day(), evidence: "All handovers checked" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已结案")
  await p.goto("/analytics?report=porttime&metric=terminal&by=arrival&q=" + box)
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
  await expect(p.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("25.00")
  await button(p, "核对").click()
  await expect(dialog(p)).toContainText("实船到港")
  await expect(dialog(p)).toContainText("8.00")
  await button(dialog(p), "关闭").click()
  await link(p, box).click()
  await expect(p).toHaveURL(boxURL)
  await fit(p)
  await p.goto(report)
  await expect(amount).toHaveText("0")
  await p.getByLabel("分析指标").selectOption("arr_original")
  await p.getByLabel("统计日期口径").selectOption("original_eta")
  await expect(amount).toHaveText("100.00%")
  await button(p, "核对").click()
  await expect(dialog(p)).toContainText("原订抵港日")
  await expect(dialog(p)).toContainText("Orion · 17E · DEHAM · " + day(-2))
  await expect(dialog(p).locator('a[href^="/consols/"]')).toHaveCount(1)
  await button(dialog(p), "关闭").click()
  await p.setViewportSize({ width: 390, height: 844 })
  await fit(p)
  await button(p, "追问报表").click()
  await question.fill("近30天海运原订抵港准点率，按实船抵港日，航次“17E”，查看来源")
  await question.press("Enter")
  await expect(proof).toContainText("业务来源 · 1 / 1")
  await expect(proof).toContainText("100.00%")
  await expect(proof).toContainText("实船 " + day(-2))
  await fit(p)
  await proof.locator('a[href="' + bookingLink + '"]').click()
  await expect(p).toHaveURL(booking)
  await expect(p.locator(".work-board")).toContainText("Destination actual")
  const closed = await currentRecord(p, jobPath)
  expect(closed.stage).toBe("closed")
  await open(p, "核对实际开航", { at: day(-17) + "T13:00", evidence: "Late sailing log" })
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText("仅补实船回执")
  await expect(p.locator(".work-choice")).toContainText(job.number)
  await fit(p)
  await button(dialog(p), "核对方案").click()
  await field(dialog(p), "evidence").fill("Verified after closeout")
  await save(p)
  await expect(p.locator(".work-board")).toContainText("Late sailing log")
  await expect(button(p, "核对实际开航")).toHaveCount(0)
  const unchanged = await currentRecord(p, jobPath)
  expect([unchanged.stage, unchanged.version]).toEqual(["closed", closed.version])
  await p.goto(report.replace("arr_missing", "dep_recorded"))
  await expect(amount).toHaveText("1")
  await fit(p)
})
