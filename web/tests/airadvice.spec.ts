// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { readFile } from "node:fs/promises"
import { test, open, button, dialog, field, fit, save, unique, link } from "./support"
import { day } from "../src/labels"

test("receive a partner pre-alert CSV without making airline capacity or recording physical movement", async ({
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
})
