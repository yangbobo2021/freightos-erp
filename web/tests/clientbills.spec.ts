// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { button, test, fit, open, save, colleague, unique } from "./support"
import { invoiced, deliverBill } from "./clientfinance"
import { portal } from "./client"

test("recipient confirms a bill, disputes an item and reads only the public resolution", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "accountant")
  try {
    const { bill, ref, customer } = await invoiced(add, manager)
    const g = await portal(browser, add, customer, ["billing"])
    try {
      await deliverBill(p, bill.id)
      await g.setViewportSize({ width: 375, height: 812 })
      await g.goto("/client/bills")
      await g.locator(".if-row").filter({ hasText: ref }).click()
      await expect(g.locator(".if-paper")).toContainText("Crane service")
      await expect(g.locator(".ip-card")).toHaveCount(0)
      await expect(g.locator("body")).not.toContainText(/毛利|gross profit/i)
      await fit(g)
      await open(g, "签收账单", { note: "Received invoice" })
      await save(g, "提交")
      await expect(g.locator(".if-account")).toContainText("已签收")
      await open(g, "提出异议", { note: "Double handling?" })
      await save(g, "提交")
      await expect(g.locator(".if-status")).toContainText("有异议")
      await p.reload()
      await expect(p.locator(".bill-event").first()).toContainText("Double handling?")
      await expect(button(p, "按账单核销")).toHaveCount(0)
      await open(p, "申请更正", {
        "credit-1": "5.81",
        reference: "ADJ-" + unique(),
        evidence: "OFFICE-CREDIT",
        reason: "Private reply",
      })
      await save(p, "提交更正")
      await manager.goto("/bills/" + bill.id)
      await open(manager, "批准更正", { reason: "Approved at desk" })
      await save(manager, "批准更正")
      await p.reload()
      await open(p, "解决异议", {
        reason: "Private resolution",
        reply: "Extra fee credited",
        evidence: "OFFICE-NOTE",
      })
      await save(p, "确认记录")
      await g.reload()
      await expect(g.locator(".if-account h2")).toHaveText("140.00")
      await expect(g.locator(".if-document")).toContainText("Extra fee credited")
      await fit(g)
      await g.emulateMedia({ media: "print" })
      const text = await g.locator("body").innerText()
      for (const w of ["Crane service", "145.81", "5.81", "140.00"]) expect(text).toContain(w)
      for (const w of ["Private", "OFFICE-", "Approved at desk"]) expect(text).not.toContain(w)
    } finally {
      await g.close()
    }
  } finally {
    await manager.close()
  }
})
