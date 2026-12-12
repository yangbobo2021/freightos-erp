// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, dialog, field, fit, save, lookup, button } from "./support"
import { day } from "../src/labels"
import { points } from "./road"

test("convert a bilingual road message with evidence and correct a proposed quantity", async ({
  page: p,
  add,
}) => {
  const { id } = await points(add)
  const body = [
    "客户委托号：REF-" + id,
    "运输要求：零担",
    "阶段：干线",
    "提货点：A" + id,
    "交付点：B" + id,
    "Pickup window: " + day(4) + " 08:00–11:00",
    "Delivery window: " + day(4) + " 13:00–18:00",
    "品名：图书",
    "货类：普货",
    "Packages: 4",
    "Gross weight: 320 kg",
    "Volume: 1.1 cbm",
  ].join("\n")
  await p.goto("/work/road-orders")
  await open(p, "识别提送要求", { message: body })
  await lookup(p, "customer", "Book Club " + id)
  await button(dialog(p), "查看方案").click()
  await expect(dialog(p)).toContainText("精确代码")
  await button(dialog(p), "核对方案").click()
  await expect(field(dialog(p), "packages")).toHaveValue("4")
  await expect(field(dialog(p), "loading")).toHaveValue(new RegExp("A" + id))
  await field(dialog(p), "packages").fill("6")
  await field(dialog(p), "confirmed").check()
  await field(dialog(p), "evidence").fill("Amended quantities with shipper")
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待派车")
  await expect(p.getByRole("table", { name: "确认更正" })).toContainText("6")
  await fit(p)
})
test("map a customer sheet and confirm both pickup orders together", async ({ page: p, add }) => {
  const { id } = await points(add)
  const header =
    "reference,kind,purpose,loading,unloading,ready,collect_by,due_from,due,goods,category,packages,weight,volume"
  const line = [
    "ltl",
    "main",
    "A" + id,
    "B" + id,
    day(5) + " 09:00",
    day(5) + " 11:00",
    day(5) + " 13:00",
    day(5) + " 15:00",
    "Books",
    "general",
    "8",
    "325",
    "0.9",
  ].join(",")
  const data = [header, "A-1," + line, "B-2," + line].join("\r\n")
  await p.goto("/work/road-batches")
  await open(p, "识别表格", { reference: "IMPORT-" + id })
  await lookup(p, "customer", "Book Club " + id)
  await field(dialog(p), "data").setInputFiles({
    name: "daily.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(data),
  })
  await expect(field(dialog(p), "data-text")).toHaveValue(data.replaceAll("\r", ""))
  await button(dialog(p), "查看方案").click()
  await expect(dialog(p)).toContainText("生成 2 份委托")
  await button(dialog(p), "核对方案").click()
  await field(dialog(p), "confirmed").check()
  await field(dialog(p), "evidence").fill("Verified instructions")
  await save(p)
  const detail = p.getByRole("table", { name: "批次明细" })
  await expect(detail).toContainText("B-2")
  await detail.getByRole("link").first().click()
  await expect(p.getByText("批量来源", { exact: true })).toBeVisible()
  await fit(p)
})
