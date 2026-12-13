// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  button,
  test,
  fit,
  open,
  save,
  dialog,
  colleague,
  unique,
  field,
  fill,
  currentRecord,
} from "./support"
import { invoiced, deliverBill } from "./clientfinance"
import { portal } from "./client"
import { day } from "../src/labels"

test("client submits proof across two invoices before verification, posting and reversal", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "accountant")
  try {
    const a = await invoiced(add, manager),
      b = await invoiced(add, manager, { party: a.party, id: a.customer })
    const g = await portal(browser, add, a.customer, ["billing", "remit"])
    const payer = "CLIENT-" + unique()
    try {
      await deliverBill(p, a.bill.id)
      await deliverBill(p, b.bill.id)
      await g.goto("/client/bills")
      await g.locator(".if-row").filter({ hasText: a.ref }).click()
      await g.setViewportSize({ width: 375, height: 812 })
      await open(g, "提交付款通知")
      await button(dialog(g), "添加账单").click()
      await dialog(g).locator(".rn-picker button").filter({ hasText: b.ref }).click()
      await fill(dialog(g), {
        "part-0": "100.00",
        "part-1": "45.10",
        amount: "145.10",
        reference: payer,
      })
      await field(dialog(g), "file").setInputFiles({
        name: "transfer.txt",
        mimeType: "text/plain",
        buffer: Buffer.from(["Paid CAD 145.10", payer, a.ref, b.ref].join("\n")),
      })
      await button(dialog(g), "核对通知").click()
      await expect(dialog(g)).toContainText("transfer.txt")
      await save(g, "确认提交")
      await expect(g.locator(".if-status")).toHaveText("待核实")
      await fit(g)
      expect((await currentRecord(p, "/bills/" + a.bill.id)).balance).toBe("145.81")
      await p.goto("/receipts")
      await p.locator(".rn-list").filter({ hasText: payer }).click()
      await expect(p.locator(".rn-hints span[data-ok=true]")).toHaveCount(4)
      await expect(p.locator(".rn-detail")).toContainText("45.81")
      await open(p, "登记实际到账", { reference: payer, evidence: "STAFF ONLY", reply: "Funds applied" })
      await save(p, "确认到账并核销")
      await expect(p.locator(".rn-detail")).toContainText("STAFF ONLY")
      await g.reload()
      await expect(g.locator(".if-account h2")).toHaveText("CAD 145.10")
      await expect(g.locator(".if-document")).toContainText("Funds applied")
      await expect(g.locator(".if-document")).not.toContainText("STAFF ONLY")
      const uri = p.url()
      await p.locator("a.btn[href^='/remittances/']").click()
      await open(p, "冲销整笔流水", { reason: "Bank reversal" })
      await save(p, "确认冲销")
      await g.reload()
      await expect(g.locator(".if-status")).toHaveText("已冲回")
      await expect(g.locator(".if-account h2")).toHaveText("CAD 0.00")
      await p.setViewportSize({ width: 375, height: 812 })
      await p.goto(uri)
      await expect(p.locator(".rn-detail")).toContainText("已冲回")
      await fit(p)
    } finally {
      await g.close()
    }
  } finally {
    await manager.close()
  }
})

test("return a notice, then link the corrected notice with the exact posted receipt", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "accountant")
  try {
    const a = await invoiced(add, manager)
    const g = await portal(browser, add, a.customer, ["billing", "remit"])
    const payer = "PAID-" + unique()
    try {
      await deliverBill(p, a.bill.id)
      for (const round of [1, 2]) {
        await g.goto("/client/receipts")
        await open(g, "提交付款通知")
        await dialog(g).locator(".rn-picker button").filter({ hasText: a.ref }).click()
        await fill(dialog(g), { amount: "145.81", reference: payer })
        await button(dialog(g), "核对通知").click()
        await save(g, "确认提交")
        await expect(g.locator(".if-status")).toHaveText("待核实")
        if (round === 2) {
          const l = (await currentRecord(p, "/bills/" + a.bill.id)).lines[0]
          await add("remittances", {
            reference: payer,
            paid_on: day(),
            amount: "145.81",
            items: [{ charge: l.charge, version: l.version, amount: "145.81" }],
          })
        }
        await p.goto("/receipts")
        await p.locator(".rn-list").filter({ hasText: payer }).click()
        if (round === 1) {
          await open(p, "退回通知", { evidence: "Internal", reply: "Please resubmit with details" })
          await save(p, "确认退回")
          await g.reload()
          await expect(g.locator(".if-document")).toContainText("Please resubmit")
        } else {
          await expect(button(p, "登记实际到账")).toHaveCount(0)
          await open(p, "关联已有收款", { evidence: "Bank line checked" })
          await save(p, "确认关联")
          await g.reload()
          await expect(g.locator(".if-status")).toHaveText("已核实")
          expect((await currentRecord(p, "/bills/" + a.bill.id)).lines[0].payments.length).toBe(1)
        }
      }
    } finally {
      await g.close()
    }
  } finally {
    await manager.close()
  }
})
