// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, unique, fit, colleague, peerAccess, dialog, link } from "./support"
import { day } from "../src/labels"

test("verify two currencies against a reviewed rate table from one job to charge detail", async ({
  page: p,
  add,
  browser,
}) => {
  const party = "Job result " + unique()
  const customer = await add("customers", { name: party })
  const job = await add("shipments", {
    customer: customer.id,
    origin: "CNSHA",
    destination: "DEHAM",
    equipment: "20GP",
    quantity: 1,
  })
  const common = { party, shipment: job.id, item: "Port handling" }
  const ar = await add("charges", { ...common, currency: "USD", direction: "AR", amount: "120.00" })
  const ap = await add("charges", { ...common, currency: "JPY", direction: "AP", amount: "1540" })
  const bill = await add(
    "charges/" + ar.id + "/invoice",
    { invoice: "SA-" + unique(), issue_on: day(-33), due_on: day(-12) },
    ar.version,
  )
  await add(
    "charges/" + ar.id + "/pay",
    { amount: "20.00", paid_on: day(), reference: "PAID-" + unique() },
    bill.version,
  )
  const fx = await add("work/exchange-rates/0/new", {
    series: unique(),
    edition: "Q4",
    kind: "planning",
    base: "USD",
    source: "Reviewed Q4 plan",
    start: day(-5),
    end: day(15),
    rows: [{ currency: "JPY", rate: "140" }],
    evidence: "Budget confirmation",
  })
  const manager = await colleague(browser, add, "manager")
  try {
    const review = await peerAccess(manager)
    await review(
      fx.link.slice(1) + "/review",
      { decision: "accept", evidence: "Rate checked" },
      fx.version,
    )
  } finally {
    await manager.close()
  }
  await p.goto("/analytics?report=profit&currency=USD&f_customer=" + customer.id)
  const main = p.locator(".mt-kpis [aria-pressed=true] b")
  await expect(main).toHaveText("120.00")
  await p.getByLabel("报表币种").selectOption("JPY")
  await expect(main).toHaveText("-1,540")
  await p.getByLabel("适用汇率表").selectOption(String(fx.id))
  await expect(main).toHaveText("15,260")
  await p.getByLabel("报表币种").selectOption("USD")
  await expect(main).toHaveText("109.00")
  await p.locator(".mt-valuation summary").click()
  await expect(p.locator(".mt-valuation")).toContainText("Reviewed Q4 plan")
  await button(p, "核对").click()
  await expect(dialog(p)).toContainText("JPY 1540")
  await expect(dialog(p).locator('a[href="/charges/' + ap.id + '"]')).toBeVisible()
  await button(dialog(p), "关闭").click()
  await button(p, "费用核销与差异").click()
  await expect(main).toHaveText("100.00")
  await expect(link(p, ar.number)).toBeVisible()
  await p.getByLabel("分析指标").selectOption("estimated_AP")
  await expect(main).toHaveText("11.00")
  await button(p, "应收账龄").click()
  await expect(main).toHaveText("100.00")
  await p.locator(".mt-plot button").nth(-2).click()
  await expect(p.locator(".mt-subset")).toContainText(day(-1))
  await expect(p.locator(".mt-records tbody")).toContainText("120.00")
  await expect(p.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("100.00")
  await p.setViewportSize({ width: 375, height: 800 })
  await fit(p)
  await add("charges", { ...common, currency: "EUR", direction: "AP", amount: "54" })
  await p.getByLabel("选择报表").selectOption("profit")
  await expect(p.locator(".mt-error")).toContainText("EUR")
  await button(p, "切回原币").click()
  await expect(p.locator(".mt-valuation")).toContainText("仅看原币")
  await fit(p)
})
