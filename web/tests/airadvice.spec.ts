// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { readFile } from "node:fs/promises"
import { test, open, button, dialog, field, fit, save, unique, link } from "./support"
import { day } from "../src/labels"

test("receive a partner pre-alert CSV and verify handler evidence through final delivery", async ({
  page: p,
  add,
}) => {
  const id = unique()
  const customer = await add("customers", { name: "Aster " + id })
  const flight = "ZP2134"
  const job = await add("shipments", {
    origin: "USJFK",
    destination: "CNPVG",
    mode: "air",
    direction: "import",
    customer: customer.id,
    equipment: "LOOSE",
    quantity: 1,
    goods: "Books",
    weight: "24",
    volume: "0.125",
    shipper: "Yard",
    consignee: "Aster",
  })
  await p.goto("/work/air-files")
  await open(p, "核对代理预报", {
    mawb: "965-12345675",
    carrier: "Elm",
    prealert: "IN " + id,
    origin_agent: "JFK forwarder",
    destination_agent: "Aster",
    pieces: "6",
    weight: "24",
    volume: "0.125",
    confirmation: "Issued by origin",
    "sectors-0-code": flight,
    "sectors-0-carrier": "Elm",
    "sectors-0-origin": "JFK",
    "sectors-0-destination": "PVG",
    "sectors-0-depart": day(-2) + "T10:00",
    "sectors-0-arrive": day(-1) + "T03:00",
  })
  const [file] = await Promise.all([
    p.waitForEvent("download"),
    dialog(p)
      .getByRole("link", { name: /下载空白清单模板/ })
      .click(),
  ])
  const template = await readFile(await file.path(), "utf8")
  expect(template).toContain("单票号")
  const csv = Buffer.from(
    "单票号,客户,分单号,件数,毛重,体积\r\n" +
      [job.number, customer.number, "HR" + id, 6, 24, 0.125].join(",") +
      "\r\n",
  )
  await field(dialog(p), "manifest").setInputFiles({
    name: "original.csv",
    mimeType: "text/csv",
    buffer: csv,
  })
  await expect(dialog(p)).toContainText("已读取")
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText(job.number)
  await expect(p.locator(".work-choice")).toContainText("新增跟踪")
  await p.setViewportSize({ width: 390, height: 860 })
  await fit(p)
  await button(dialog(p), "核对方案").click()
  await field(dialog(p), "evidence").fill("Original seen")
  await save(p)
  await expect(p.locator(".work-board")).toContainText("收到的代理预报")
  const record = p.url()
  await expect(button(p, "登记订舱")).toHaveCount(0)
  await expect(button(p, "到货拆单")).toHaveCount(0)
  await expect(p.locator(".work-board")).toContainText("收运前还需复核 1 票")
  const [original] = await Promise.all([p.waitForEvent("download"), button(p, "原预报清单").click()])
  expect(await readFile(await original.path())).toEqual(csv)
  await fit(p)
  await link(p, job.number).click()
  await expect(p.locator(".house-flight")).toContainText("代理订舱")
  await expect(p.locator(".house-flight")).toContainText("待收运")
  await link(p, flight).click()
  await expect(p.locator(".work-board")).toContainText("仅跟踪")
  await expect(button(p, "调整舱位")).toHaveCount(0)
  await fit(p)
  await p.goto(record)
  await open(p, "复核运单", { evidence: "Signed AWB" })
  await field(dialog(p), "house").selectOption({ index: 1 })
  await save(p)
  await p
    .locator(".work-scroll")
    .getByRole("link", { name: /^AB[0-9]+/ })
    .first()
    .click()
  await open(p, "登记地勤回执", { agent: "Elm Station", at: day(-2) + "T06:20", evidence: "GHA 5561" })
  await expect(field(dialog(p), "tallies-0-pieces")).toHaveValue("6")
  await save(p)
  await expect(p.locator(".work-board")).toContainText("Elm Station")
  await expect(button(p, "登记配载")).toHaveCount(0)
  await fit(p)
  await open(p, "登记航段起飞", { at: day(-2) + "T10:10", evidence: "Flight report 901" })
  await save(p)
  await open(p, "航段到货理货", { at: day(-1) + "T04:20", evidence: "Tally #6" })
  await save(p)
  await open(p, "核对本段交接", { evidence: "All goods" })
  await save(p)
  await p.goto(record)
  await open(p, "到货拆单", { received: day(-1) + "T05:30", evidence: "Decoded" })
  await save(p)
  await open(p, "核对整票进度", { booked_on: day(-3) })
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText("3 个节点")
  await expect(p.locator(".work-choice")).toContainText("Flight report 901")
  await expect(p.locator(".work-choice")).toContainText("清关")
  await fit(p)
  await button(dialog(p), "核对方案").click()
  await field(dialog(p), "evidence").fill("Checked GHA 5561")
  await save(p)
  await expect(p.locator(".work-board")).toContainText("凭放行依据办理清关")
  await link(p, job.number).click()
  await expect(p.locator(".house-flight")).toContainText("已交接")
  await expect(p.locator("body")).toContainText("Flight report 901")
  await open(p, "登记放行", { occurred_on: day(-1), evidence: "Release 901" })
  await save(p)
  await expect(button(p, "登记签收")).toHaveCount(0)
  await link(p, "办理分单放货").click()
  await open(p, "分单放货", { release_to: "Aster", at: day(-1) + "T13:30", evidence: "R-02" })
  await field(dialog(p), "house").selectOption({ index: 1 })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已放货")
  await link(p, job.number).click()
  await open(p, "登记签收", { evidence: "Signed by Aster" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已签收")
  await fit(p)
})
