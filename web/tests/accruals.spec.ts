// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { readFile } from "node:fs/promises"
import { test, button, dialog, fit, link, open, save, unique } from "./support"
import { day } from "../src/labels"

test("recognize a service, prepare a supplier note and recover the month-end balance", async ({
  page: p,
  add,
}) => {
  const party = "ShipCo " + unique()
  const customer = await add("customers", { name: "Exporter " + unique() })
  const job = await add("shipments", {
    origin: "CNSHA",
    destination: "NLRTM",
    equipment: "20GP",
    quantity: 1,
    customer: customer.id,
  })
  const fee = await add("charges", {
    shipment: job.id,
    party,
    direction: "AP",
    currency: "USD",
    item: "Gate services",
    amount: "182.30",
  })
  await p.goto("/charges")
  await link(p, "成本预提").click()
  await button(p, "新增预提").click()
  await p.getByLabel("选择费用 " + fee.number).check()
  await open(p, "计提成本 · 1", {
    service_on: day(-20),
    due_on: day(-4),
    evidence: "Gate interchange slip C179",
  })
  await dialog(p)
    .getByLabel("预提金额 " + fee.number)
    .fill("187.51")
  await save(p, "确认计提")
  await p.getByLabel("查找预提").fill(party)
  const row = p.locator(".bill-page tbody tr").filter({ hasText: party })
  await expect(row).toContainText("已逾期")
  await expect(row).toContainText("187.51")
  await row.getByRole("checkbox").check()
  await open(p, "跟进供应商 · 1", { evidence: "Mail sent G1" })
  await button(dialog(p), "English").click()
  const dl = p.waitForEvent("download")
  await button(dialog(p), "下载催单稿").click()
  const text = await readFile(await (await dl).path(), "utf8")
  expect(text).toContain("Please send")
  expect(text).toContain(job.number)
  expect(text).not.toContain("187.51")
  expect(text).not.toContain("182.30")
  await save(p, "记录已联系")
  await expect(row).not.toContainText("已逾期")
  await p.setViewportSize({ width: 375, height: 780 })
  await fit(p)
  await row.getByRole("button").click()
  await expect(dialog(p)).toContainText("Mail sent G1")
  await button(dialog(p), "撤回预提").click()
  await dialog(p).getByLabel("撤回原因").fill("Superseded")
  await save(p, "撤回并还原预估")
  await expect(row).toHaveCount(0)
  await p.getByLabel("截至").fill(day(-3))
  await expect(row).toContainText("已逾期")
  await expect(row.getByRole("checkbox")).toHaveCount(0)
  await fit(p)
})
