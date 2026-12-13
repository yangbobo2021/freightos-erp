// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { test, button, dialog, open, link, fit, colleague, save } from "./support"
import { portal, house } from "./client"
import { deliverBill, invoiced } from "./clientfinance"

const all = [
  "track",
  "documents",
  "packing",
  "quotes",
  "booking",
  "service",
  "extras",
  "billing",
  "remit",
]
async function active(p: Page) {
  await expect
    .poll(() =>
      p.locator(".portal-nav .active").evaluate((a) => {
        const parent = a.parentElement!.getBoundingClientRect(),
          box = a.getBoundingClientRect()
        const intact = Array.from(a.parentElement!.querySelectorAll("a span")).every((s) => {
          const rect = s.getBoundingClientRect()
          return (
            rect.left >= parent.right - 1 ||
            rect.right <= parent.left + 1 ||
            (rect.left >= parent.left - 1 && rect.right <= parent.right + 1)
          )
        })
        return intact && box.left >= parent.left - 1 && box.right <= parent.right + 1
      }),
    )
    .toBe(true)
}
test("one client desk follows live shipments and drops signed invoices from the queue across languages", async ({
  page: p,
  add,
  browser,
}) => {
  const customer = await house(add)
  const accountant = await colleague(browser, add, "accountant")
  try {
    const a = await invoiced(add, accountant, {
      id: customer.customer.id,
      party: "Sea State " + customer.identity,
    })
    const g = await portal(browser, add, customer.customer.id, all)
    try {
      await deliverBill(p, a.bill.id)
      await g.goto("/client/")
      await expect(g.locator(".ph-ledger")).toContainText("145.81")
      await link(g, customer.job.number).click()
      await expect(g.locator("h1")).toContainText(customer.job.number)
      await link(g, "客户首页").click()
      await g.setViewportSize({ width: 360, height: 760 })
      await fit(g)
      await g.locator(".ph-next").filter({ hasText: a.ref }).click()
      await active(g)
      await open(g, "签收账单")
      await save(g, "提交")
      await expect(g.locator(".if-account")).toContainText("已签收")
      await button(g, "全部功能").click()
      await link(dialog(g), "客户首页").click()
      await expect(g.locator(".ph-queue header>b")).toHaveText("0")
      await button(g, "EN").click()
      await button(g, "All tools").click()
      await expect(dialog(g).getByRole("link")).toHaveCount(14)
      await link(dialog(g), "Payment notices").click()
      await expect(g.locator("h1")).toHaveText("Payment notices")
      await active(g)
      await fit(g)
      await button(g, "中文").click()
      await expect(g.locator("h1")).toHaveText("付款通知")
      await active(g)
      await g.setViewportSize({ width: 1280, height: 800 })
      await active(g)
      await fit(g)
    } finally {
      await g.close()
    }
  } finally {
    await accountant.close()
  }
})
