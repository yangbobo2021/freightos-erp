// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, field, dialog, lookup, button, save, fit, unique, link } from "./support"
import { day } from "../src/labels"

test("receive an agent sea manifest, reconcile an existing job and verify origin loading", async ({
  page: p,
  add,
}) => {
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
  await p.goto("/shipments/" + job.id)
  await open(p, "确认预报", { occurred_on: day(-19), evidence: "Origin confirmed" })
  await save(p)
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
  await fit(p)
})
