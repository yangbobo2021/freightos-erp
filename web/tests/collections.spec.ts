// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, link, dialog, open, save, field, fill, unique, fit } from "./support"
import { day } from "../src/labels"

test("follow a promise from a reminder draft through partial receipts and a reversal", async ({
  page: p,
  add,
}) => {
  const party = "Pacific International Forwarding " + unique()
  const customer = await add("customers", { name: party })
  const job = await add("shipments", {
    customer: customer.id,
    origin: "CNSHA",
    destination: "DEHAM",
    equipment: "20GP",
    quantity: 1,
  })
  const line = await add("charges", {
    party,
    shipment: job.id,
    direction: "AR",
    amount: "1499.17",
    currency: "USD",
    item: "Ocean freight",
  })
  const invoice = "INV-" + unique()
  const bill = await add(
    "charges/" + line.id + "/invoice",
    { invoice, issue_on: day(-63), due_on: day(-20) },
    line.version,
  )
  await p.goto("/aging")
  await link(p, "回款跟进").click()
  await p.getByLabel("查找往来单位").fill(party)
  await link(p, party).click()
  await expect(p.locator(".rc-letter")).toContainText(invoice)
  await p.getByLabel("草稿语言").selectOption("en")
  await expect(p.locator(".rc-letter")).toContainText("USD 1499.17")
  const file = p.waitForEvent("download")
  await button(p, "下载草稿").click()
  expect((await file).suggestedFilename()).toMatch(/USD-en.txt/)
  await expect(p.locator(".rc-history")).toHaveCount(0)
  await open(p, "登记跟进")
  await field(dialog(p), "kind").selectOption("promise")
  await fill(dialog(p), {
    promised: "950",
    pay_by: day(3),
    evidence: "Customer reply by email",
    decision: "Agreed first payment",
  })
  await save(p, "保存记录")
  await expect(p.locator(".rc-advice")).toContainText("待兑现")
  await expect(p.locator(".rc-letter")).toHaveCount(0)
  const pay = await add("remittances", {
    reference: "WIRE-" + unique(),
    amount: "630.21",
    paid_on: day(),
    items: [{ charge: bill.id, amount: "630.21", version: bill.version }],
  })
  await p.reload()
  await expect(p.locator(".rc-advice")).toContainText("319.79")
  await expect(p.locator(".rc-history")).toContainText("部分兑现")
  await p.locator(".rc-history summary").click()
  await expect(p.locator(".rc-history")).toContainText("1,499.17")
  await p.setViewportSize({ width: 375, height: 800 })
  await fit(p)
  await add("remittances/" + pay.id + "/reverse", { reason: "Refunded to sender" }, pay.version)
  await p.reload()
  await expect(p.locator(".rc-advice")).toContainText("已冲回")
  await expect(p.locator(".rc-advice")).toContainText("950.00")
  await link(p, "往来对账").click()
  await link(p, "查看回款跟进").click()
  await expect(p.locator(".rc-history")).toContainText("Agreed first payment")
  await fit(p)
})
