// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, currentRecord, button, field, dialog, fit, open, save, colleague } from "./support"
import { invoiced, deliverBill } from "./clientfinance"
import { day } from "../src/labels"
import { portal } from "./client"

test("confirm a statement after a finance response, open a named bill and export in the phone layout", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "accountant")
  try {
    const { bill, ref, customer, party } = await invoiced(add, manager)
    const g = await portal(browser, add, customer, ["billing"])
    try {
      await deliverBill(p, bill.id)
      const q = new URLSearchParams({
        from_on: day(-14),
        as_of: day(),
        party,
        currency: "CAD",
        direction: "AR",
      })
      await p.goto("/statements?" + q)
      await open(p, "保存对账版本")
      await save(p, "保存版本")
      await open(p, "门户交付")
      await expect(dialog(p).locator(".sc-report")).toContainText(ref)
      await field(dialog(p), "contact").selectOption({ index: 1 })
      await save(p, "确认发布")
      await g.setViewportSize({ width: 375, height: 812 })
      await g.goto("/client/statements")
      await g.locator(".if-row").first().click()
      await expect(g.locator(".sc-report")).toContainText("145.81")
      const columns = (selector: string) =>
        g.locator(selector).evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" ").length)
      expect(await columns(".sc-bands")).toEqual(2)
      expect(await columns(".sc-tables")).toEqual(1)
      await fit(g)
      const file = g.waitForEvent("download")
      await button(g, "导出工作簿").click()
      expect((await file).suggestedFilename()).toContain("-CAD.xlsx")
      await open(g, "反馈差异", { note: "Which invoice includes handling?" })
      await save(g, "提交")
      await expect(g.locator(".if-status")).toHaveText("有差异")
      expect((await currentRecord(p, "/bills/" + bill.id)).state).toBe("issued")
      await p.reload()
      await expect(p.locator(".sc-answer")).toContainText("Which invoice")
      await open(p, "答复对账差异", { note: "Please check " + ref, evidence: "INTERNAL ONLY" })
      await save(p, "确认答复")
      await g.reload()
      await expect(g.locator(".if-document")).not.toContainText("INTERNAL ONLY")
      await expect(g.locator(".if-document")).toContainText("Please check " + ref)
      await open(g, "确认一致")
      await save(g, "提交")
      await expect(g.locator(".if-status")).toHaveText("核对一致")
      await g.locator(".sc-report a").click()
      await expect(g.locator(".if-account")).toContainText("145.81")
      await fit(g)
    } finally {
      await g.close()
    }
  } finally {
    await manager.close()
  }
})
