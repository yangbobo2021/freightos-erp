// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, link, unique, fit } from "./support"
import { day } from "../src/labels"

test("reconcile a daily cash bar with underlying invoices, overdue obligations and export", async ({
  page: p,
  add,
}) => {
  const party = "Daily cash account " + unique()
  const customer = await add("customers", { name: party })
  const job = await add("shipments", {
    customer: customer.id,
    origin: "CNSHA",
    destination: "DEHAM",
    equipment: "20GP",
    quantity: 1,
  })
  async function invoice(direction: string, offset: number, amount: string, currency = "USD") {
    const ref = "DOC" + unique()
    const line = await add("charges", {
      party,
      shipment: job.id,
      direction,
      amount,
      currency,
      item: "Handling",
    })
    await add(
      "charges/" + line.id + "/invoice",
      { invoice: ref, issue_on: day(-50), due_on: day(offset) },
      line.version,
    )
    return ref
  }
  const overdue = await invoice("AR", -6, "272")
  const ref = await invoice("AR", 1, "1910.56")
  await invoice("AP", 1, "810.02")
  await invoice("AR", 11, "372.27")
  await invoice("AR", 4, "13075", "JPY")
  await p.goto("/collections")
  await link(p, "收付预测").click()
  await p.getByLabel("按往来单位筛选").fill(party)
  await p.getByLabel("预测期间").selectOption("14")
  await p.getByLabel("预计依据").selectOption("terms")
  await button(p, "USD").click()
  await expect(p.locator(".cf-net")).toContainText("1,472.81")
  await p.locator(".cash-plot button").nth(1).click()
  await expect(p.locator(".cf-detail tbody tr")).toHaveCount(2)
  await expect(link(p, ref)).toBeVisible()
  await p.getByLabel("收付方向").selectOption("AP")
  await expect(p.locator(".cf-detail tbody tr")).toHaveCount(1)
  await expect(p.locator(".cf-detail tbody")).toContainText("810.02")
  await p.locator(".cash-sets button").filter({ hasText: "待确认" }).click()
  await expect(link(p, overdue)).toBeVisible()
  const file = p.waitForEvent("download")
  await button(p, "导出全部币种").click()
  expect((await file).suggestedFilename()).toMatch(/^Cash-.*xlsx$/)
  await p.setViewportSize({ width: 375, height: 820 })
  await fit(p)
  await button(p, "JPY").click()
  await expect(p.locator(".cf-net")).toContainText("13,075")
  await p.getByLabel("预测期间").selectOption("90")
  await expect(p.locator(".cash-plot button")).toHaveCount(90)
  await fit(p)
  await button(p, "USD").click()
  await link(p, "查看回款跟进").click()
  await expect(p.locator(".rc-letter")).toContainText(overdue)
})
