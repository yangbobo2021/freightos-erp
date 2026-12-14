// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  printedPage,
  open,
  lookup,
  save,
  fit,
  button,
  link,
  dialog,
  field,
  unique,
  fill,
} from "./support"
import { day } from "../src/labels"

test("assemble two airwaybills, preview cargo labels, search from capacity and reserve space", async ({
  page: p,
  add,
}) => {
  const customer = await add("customers", { name: "Larch " + unique() })
  const lane = { origin: "CNPVG", destination: "DEFRA", mode: "air" }
  const c = await add("consols", {
    ...lane,
    carrier: "Pine Air",
    vessel: "A330",
    voyage: "PN721",
    etd: day(2),
    eta: day(3),
    mbl: "947-12345675",
  })
  const jobs = []
  for (const suffix of ["A", "B"])
    jobs.push(
      await add("shipments", {
        ...lane,
        consol: c.id,
        customer: customer.id,
        hbl: "BLC-" + suffix,
        quantity: 1,
        equipment: "LOOSE",
        goods: "Books",
        weight: "100",
        volume: "1.2",
        packages: 4,
        shipper: "J. Lee",
        consignee: "M. Klein",
      }),
    )
  await p.goto("/")
  await link(p, "空运中心").click()
  await link(p, "航班与舱位").click()
  await open(p, "登记航班", {
    carrier: "Pine Air",
    aircraft: "A330",
    code: "PN721",
    origin: "PVG",
    destination: "FRA",
    cutoff: day(2) + "T05:00",
    depart: day(2) + "T09:00",
    // Frankfurt local arrival is still on day 2 in the Shanghai office, before the original ETA.
    arrive: day(2) + "T15:30",
    pieces: "10",
    weight: "220",
    volume: "2.4",
    reference: "S-88",
  })
  await expect(dialog(p).locator(".work-time-box").last()).toContainText("Europe/Berlin")
  await save(p, "保存")
  await expect(p.locator("h1")).toContainText("PN721")
  await expect(p.locator(".work-facts")).toContainText("Asia/Shanghai")
  await expect(p.locator(".work-facts")).toContainText("Europe/Berlin")
  await link(p, "航空档案").click()
  await open(p, "建立航空档案")
  await lookup(p, "consol", c.number)
  await fill(dialog(p), {
    origin_agent: "Shanghai",
    destination_agent: "Frankfurt",
    prealert: "EU Alert 97",
    pieces: "8",
    weight: "200",
    volume: "2.4",
  })
  await save(p, "保存")
  await expect(p.locator(".work-board")).toContainText("BLC-A")
  await button(p, "单据与打印").click()
  await expect(p.locator(".work-print")).toContainText("BLC-B")
  await p.getByLabel("打印语言").selectOption("en")
  await expect(p.locator(".work-print")).toContainText("Master air waybill")
  await p.getByLabel("选择单据").selectOption({ label: "分运单核对件 · BLC-A" })
  const house = await printedPage(p)
  for (const word of ["House air waybill", "947-12345675", "BLC-A", "Books", "Working copy"])
    expect(house).toContain(word)
  expect(house).not.toMatch(/BLC-B|核对件|操作备注/)
  await p.getByLabel("打印语言").selectOption("zh")
  await p.getByLabel("选择单据").selectOption({ label: "货物标签 · BLC-A" })
  await expect(p.locator(".work-labels svg[role=img]")).toHaveCount(4)
  await expect(p.locator(".work-labels svg").first().locator("rect").first()).toBeAttached()
  await field(p, "from").fill("3")
  await expect(p.locator(".work-labels section")).toHaveCount(2)
  const bytes = await p.pdf({ format: "A4", printBackground: true })
  expect(bytes.length).toBeGreaterThan(10000)
  await button(p, "返回作业").click()
  for (const key of ["BLC-A", "BLC-B"]) {
    await open(p, "复核运单", { evidence: "Original signed instructions" })
    await field(dialog(p), "house").selectOption({ label: key })
    await save(p)
    await expect(p.locator(".work-block").filter({ hasText: "分单凭据" })).toContainText(key)
  }
  await open(p, "智能选路", { earliest: day(1) + "T09:00", latest: day(3) + "T09:00" })
  await expect(dialog(p).locator(".work-time-box").first()).toContainText("Asia/Shanghai · UTC+08:00")
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText("PN721")
  await button(dialog(p), "核对方案").click()
  await fill(dialog(p), { request_ref: "PN-7788" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待承运确认")
  await open(p, "承运确认", { evidence: "PN-7788 / Confirmed" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已确认")
  await p.setViewportSize({ width: 390, height: 860 })
  await fit(p)
  await p.locator(".work-scroll").getByRole("link", { name: "PN721" }).first().click()
  await expect(p.locator(".work-stats div").first().locator("dd")).toHaveText("2")
  await fit(p)
  await p.goto("/shipments/" + jobs[0].id)
  const air = p.locator(".house-flight")
  await expect(air).toContainText("4 / 4")
  await expect(air).toContainText("BLC-A")
  await expect(air).not.toContainText("BLC-B")
  await expect(p.locator(".voyage-line")).toContainText("ETA · " + day(2))
  await expect(air).toContainText(day(3))
  await fit(p)
  await air.getByRole("link", { name: /^AB/ }).click()
  await expect(p.locator("h1 .badge")).toHaveText("已确认")
})

test("build a ULD, record a shortage, recover through the assigned task and reconcile the master", async ({
  page: p,
  add,
}) => {
  const customer = await add("customers", { name: "Pinecone " + unique() })
  const lane = { origin: "CNPVG", destination: "GBLHR", direction: "import", mode: "air" }
  const c = await add("consols", {
    ...lane,
    carrier: "Birch Air",
    vessel: "B777",
    voyage: "BE521",
    etd: day(-3),
    eta: day(-2),
    mbl: "958-12345675",
  })
  await add("shipments", {
    ...lane,
    consol: c.id,
    customer: customer.id,
    direct: true,
    quantity: 1,
    equipment: "ULD",
    goods: "Cotton",
    weight: "100",
    volume: "1.2",
    packages: 5,
    shipper: "J. Lee",
    consignee: "M. Klein",
  })
  const f = await add("work/flights/0/new", {
    origin: "PVG",
    destination: "LHR",
    carrier: "Birch Air",
    aircraft: "B777",
    code: "BE521",
    cutoff: day(-3) + "T05:00+08:00",
    depart: day(-3) + "T09:00+08:00",
    arrive: day(-3) + "T22:30+08:00",
    pieces: "10",
    weight: "220",
    volume: "2.4",
    reference: "BR-77",
  })
  const file = await add("work/air-files/0/new", {
    consol: c.id,
    origin_agent: "Shanghai",
    destination_agent: "Heathrow",
    prealert: "Pre BR",
    pieces: "5",
    weight: "100",
    volume: "1.2",
  })
  const u = await add("work/air-units/0/new", {
    flight: f.id,
    code: "AKE09891BE",
    owner: "Birch",
    tare: "90",
    gross_limit: "330",
    cube_limit: "1.9",
  })
  await p.goto(file.link)
  await open(p, "复核运单", { evidence: "Signed documents" })
  await field(dialog(p), "house").selectOption({ index: 1 })
  await save(p)
  await open(p, "登记订舱", { request_ref: "C-501", confirmation: "BR response 507" })
  await lookup(p, "flights-0-flight", "BE521")
  await field(dialog(p), "recorded").check()
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已确认")
  const booking = p.url()
  await open(p, "建议配载")
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText("AKE09891BE")
  await button(dialog(p), "核对方案").click()
  await fill(dialog(p), { receipt: "Handover W11" })
  await save(p)
  await open(p, "登记收运", { at: day(-3) + "T04:30", evidence: "WH-02" })
  await save(p)
  await link(p, "AKE09891BE").click()
  await expect(p).toHaveURL(new RegExp(u.link + "$"))
  await open(p, "登记封签", { seal: "Seal-82" })
  await save(p)
  await p.goto(booking)
  await open(p, "登记航段起飞", { at: day(-3) + "T09:32", evidence: "Terminal 42" })
  await save(p)
  await open(p, "航段到货理货", {
    at: day(-3) + "T21:56",
    "tallies-0-pieces": "4",
    evidence: "Tally 4 of 5",
  })
  await save(p)
  await p.getByRole("link", { name: /^AIH\d+/ }).click()
  await expect(p.locator(".work-stats")).toContainText("少到")
  await p.getByRole("link", { name: /^T\d+/ }).click()
  await expect(button(p, "完成任务")).toHaveCount(0)
  await link(p, "处理关联业务").click()
  await open(p, "登记补到", { at: day(-2) + "T09:10", pieces: "1", evidence: "Final piece" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已结案")
  await p.goto(booking)
  await open(p, "核对本段交接", { evidence: "Reconciled 5" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("到货已核对")
  await p.goto(file.link)
  await open(p, "到货拆单", { received: day(-2) + "T10:00", evidence: "Breakdown 03" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已拆单")
})
