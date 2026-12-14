// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, button, dialog, currentRecord, fit, open, save, unique } from "./support"

test("Split air lots keep distinct jobs, documented reply times and operating lanes", async ({
  page: p,
  add,
}) => {
  test.slow()
  const key = unique(),
    date = day(-4),
    carrier = "Meridian Air " + key
  const stamp = (hour: string) => date + "T" + hour + ":00+08:00"
  const qty = { weight: "120", volume: "1.2" }
  const lane = { mode: "air", origin: "DEFRA", destination: "CNPVG", direction: "import" }
  const customer = await add("customers", { name: "University Press " + key })
  const c = await add("consols", {
    ...lane,
    carrier,
    vessel: "A330",
    voyage: "QN824",
    etd: date,
    eta: date,
    mbl: "974-12345675",
  })
  await add("shipments", {
    ...lane,
    ...qty,
    consol: c.id,
    customer: customer.id,
    equipment: "LOOSE",
    packages: 12,
    quantity: 1,
    goods: "Textbooks",
    hbl: "HL-" + key,
    shipper: "Printers " + key,
    consignee: "University Press",
  })
  const f = await add("work/flights/0/new", {
    ...qty,
    pieces: 12,
    origin: "FRA",
    destination: "PVG",
    carrier,
    code: "QN824",
    aircraft: "A330",
    cutoff: stamp("06"),
    depart: stamp("09"),
    arrive: stamp("21"),
    reference: "Carrier schedule " + key,
  })
  const file = await add("work/air-files/0/new", {
    ...qty,
    pieces: 12,
    consol: c.id,
    origin_agent: "Frankfurt",
    destination_agent: "Shanghai",
    prealert: key,
  })
  async function act(path: string, cmd: string, data: object) {
    return add(path.slice(1) + "/" + cmd, data, (await currentRecord(p, path)).version)
  }
  const house = String((await currentRecord(p, file.link)).content.extra.houses[0].id)
  await act(file.link, "review", { house, evidence: "Reviewed waybill" })
  const bookings = []
  for (const i of [1, 2]) {
    const b = await act(file.link, "request", {
      allocations: [{ house, weight: "60", pieces: 6, volume: ".6" }],
      flights: [{ flight: f.id }],
      recorded: true,
      request_ref: "AB-" + i + "-" + key,
      confirmation: "Mail receipt " + i,
      ...(i === 1 ? { applied_at: stamp("01"), answered_at: stamp("02") } : {}),
    })
    bookings.push(b)
    await act(b.link, "pack", { receipt: "Warehouse release " + i })
    for (const [event, time] of [
      ["receive", "05"],
      ["depart", "09"],
      ["arrive", "21"],
      ["handover", ""],
    ]) {
      await act(b.link, event, {
        ...(time ? { at: stamp(time) } : {}),
        evidence: "Terminal " + i + " " + event,
      })
    }
  }
  const metrics = p.getByLabel("分析指标")
  const filters = "&f_carrier=" + encodeURIComponent(carrier)
  const value = p.locator(".mt-kpis [aria-pressed=true] b")
  const rows = p.locator(".mt-records tbody tr")
  const q = dialog(p).getByLabel("业务问题")
  const proof = dialog(p).locator(".answer-basis").last()
  const times = "/analytics?report=air&metric=actual_response" + filters
  await p.goto(times)
  await expect(rows).toHaveCount(2)
  await expect(value).toHaveText("1.00")
  await expect(p.locator(".mt-kpis")).toContainText("50.00%")
  await button(p, "追问报表").click()
  await q.fill("近30天空运订舱响应时刻不全")
  await q.press("Enter")
  await expect(proof).toContainText(bookings[1].number)
  await expect(proof).not.toContainText(bookings[0].number)
  await expect(proof).toContainText("命中订舱 · 1 / 1")
  await expect(proof.getByRole("link", { name: "查看命中订舱" })).toHaveAttribute(
    "href",
    /include=positive/,
  )
  await proof.locator('a[href="' + bookings[1].link + '"]').click()
  await expect(p.locator("main")).toContainText("首次确认航段")
  await open(p, "核对申请与答复时刻", {
    applied_at: date + "T01:00",
    answered_at: date + "T04:00",
    evidence: "Carrier reply supplied",
  })
  await save(p)
  await expect(p.locator("main")).toContainText("时刻补正前记录")
  await p.goto(times)
  await expect(value).toHaveText("2.00")
  await expect(p.locator(".mt-kpis")).toContainText("100.00%")
  await p.getByLabel("统计日期口径").selectOption("answered")
  await expect(rows).toHaveCount(2)
  await metrics.selectOption("original_ontime")
  await expect(value).toHaveText("100.00%")
  await button(p, "追问报表").click()
  await q.fill("近30天空运订舱平均实际响应时长按航司")
  await q.press("Enter")
  for (const b of bookings) await expect(proof).toContainText(b.number)
  await expect(proof).toContainText("实际首次答复")
  await p.goto("/analytics?report=flights&metric=carried" + filters)
  await expect(rows).toHaveCount(2)
  await expect(value).toHaveText("1")
  const groups = p.getByLabel("分组维度")
  await groups.selectOption("origin")
  await expect(p.locator(".mt-rank")).toContainText("DEFRA")
  await groups.selectOption("destination")
  await expect(p.locator(".mt-rank")).toContainText("CNPVG")
  for (const [metric, n] of [
    ["bookings", "2"],
    ["pieces", "12"],
    ["first_kg", "120.000"],
    ["airborne", "1"],
  ]) {
    await metrics.selectOption(metric)
    await expect(value).toHaveText(n)
  }
  await p.setViewportSize({ width: 375, height: 780 })
  await fit(p)
  await button(p, "追问报表").click()
  await q.fill("近30天实际承运票数按航司")
  await q.press("Enter")
  await expect(proof).toContainText("QN824")
  await expect(proof.locator('a[href^="/work/air-bookings/"]')).toHaveCount(1)
  await fit(p)
})
