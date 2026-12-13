// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, unique, link, button, open, save, fit } from "./support"
import { day } from "../src/labels"

test("recalculate after a backdated payment while preserving the printed statement", async ({
  page: p,
  add,
}) => {
  const party = "Client Port Management and International Supply Services " + unique()
  const client = await add("customers", { name: party })
  const job = await add("shipments", {
    customer: client.id,
    origin: "JPCHB",
    destination: "TWKHH",
    equipment: "20GP",
    quantity: 1,
  })
  const cost = await add("charges", {
    shipment: job.id,
    party,
    amount: "5011.973",
    currency: "KWD",
    direction: "AR",
    item: "Forwarding and final delivery to client terminal",
  })
  const reference = "INVOICE-" + unique() + "-FINAL-TERMINAL-CHARGE-2025-A"
  const row = await add(
    "charges/" + cost.id + "/invoice",
    { invoice: reference, issue_on: day(-64), due_on: day(-22) },
    cost.version,
  )
  await p.goto("/aging")
  await link(p, "期间对账").click()
  await p.getByLabel("起始日").fill(day(-75))
  await p.getByLabel("查询往来单位").fill(party)
  await button(p, "期末账龄").click()
  await link(p, party).click()
  await expect(p.locator(".period-paper")).toContainText(reference)
  await expect(p.locator(".period-book").first()).toContainText("5,011.973")
  await open(p, "保存对账版本")
  await save(p, "保存版本")
  await expect(p.locator(".period-note")).toContainText("保留版本")
  const url = p.url()
  const file = p.waitForEvent("download")
  await button(p, "导出工作簿").click()
  expect((await file).suggestedFilename()).toMatch(/ST.+KWD.xlsx/)
  await add(
    "charges/" + row.id + "/pay",
    { amount: "251.351", reference: "WIRE" + unique(), paid_on: day(-8) },
    row.version,
  )
  await link(p, "查看重算结果 ↗").click()
  await expect(p.locator(".period-book").first()).toContainText("4,760.622")
  await p.setViewportSize({ width: 375, height: 780 })
  await fit(p)
  await link(p, "历次对账版本 ↗").click()
  await p.locator("tbody a").first().click()
  await expect(p).toHaveURL(url)
  await expect(p.locator(".period-book").first()).toContainText("5,011.973")
  await expect(p.locator(".period-paper")).not.toContainText("4,760.622")
  await fit(p)
  await p.setViewportSize({ width: 794, height: 1123 })
  await p.emulateMedia({ media: "print" })
  await expect(p.locator(".period-paper header")).toContainText(party)
  await expect(p.locator(".period-note")).toBeHidden()
  const clipped = await p
    .locator(".period-paper td")
    .evaluateAll((nodes) =>
      nodes.filter((n) => n.scrollWidth > n.clientWidth + 1).map((n) => n.textContent),
    )
  expect(clipped).toEqual([])
})
