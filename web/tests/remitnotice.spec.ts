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

test("review a local payment letter against two unshared invoices and post only from bank evidence", async ({
  page: p,
  add,
  browser,
}) => {
  const reviewer = await colleague(browser, add, "accountant")
  try {
    const a = await invoiced(add, reviewer)
    const b = await invoiced(add, reviewer, { party: a.party, id: a.customer })
    const token = "WF-" + unique()
    const source = [
      "付款人：" + a.party,
      "付款日期：" + day(),
      "付款参考：" + token,
      "付款金额：CAD 151.21",
      "账单 " + a.ref + " 145.81",
      "账单 " + b.bill.number + " 5.40",
      "> 账单 AR-OLD 1000.00",
    ].join("\n")
    await p.goto("/")
    await field(p, "instruction").fill(source)
    await expect(p.locator(".goal-kind option:checked")).toContainText("核对付款来件")
    const box = p.locator(".plan-box")
    await p.locator(".goal-kind").selectOption("query")
    await expect(button(box, "查询")).toBeVisible()
    await p.locator(".goal-kind").selectOption("remit")
    await button(box, "核对报付").click()
    const d = dialog(p)
    await expect(field(d, "body")).toHaveValue(source)
    await field(d, "body").fill("x".repeat(60001))
    await expect(button(d, "读取原件")).toBeDisabled()
    await expect(field(d, "body")).toHaveValue("x".repeat(60001))
    await field(d, "body").fill(source)
    await button(d, "读取原件").click()
    await expect(d).toContainText("已跳过引用")
    await expect(field(d, "invoice-1")).toHaveValue(b.bill.number)
    await expect(field(d, "invoice-2")).toHaveCount(0)
    await expect(field(d, "reference")).toHaveValue(token)
    await d.locator(".rm-marks summary").click()
    await expect(d.locator(".rm-scroll").first()).toContainText("账单 " + a.ref + " 145.81")
    await fill(d, { "allocation-0": "140", evidence: "核对客户出纳盖章回单", note: "月结入账待核" })
    await expect(d.locator(".rm-sum")).toContainText("与报付总额不符")
    await expect(button(d, "核对分配")).toBeDisabled()
    await fill(d, { "allocation-0": "145.81" })
    await button(d, "核对分配").click()
    await expect(d.locator(".rm-summary")).toHaveCount(2)
    await expect(d.locator(".rm-proposal")).toContainText(a.party)
    await expect(d.locator(".rm-summary").last()).toContainText(b.ref)
    await expect(d.locator(".rm-summary").last()).toContainText("CAD 5.40")
    await expect(button(d, "登记待核通知")).toBeDisabled()
    await button(d, "上一步").click()
    await expect(field(d, "note")).toHaveValue("月结入账待核")
    await button(d, "核对分配").click()
    await d.getByRole("checkbox").check()
    await save(p, "登记待核通知")
    await expect(p).toHaveURL(/receipts\/\d+$/)
    await expect(p.locator(".rm-capture")).toContainText("核对客户出纳盖章回单")
    await expect(p.locator(".rm-jobs a[href^='/shipments/']")).toHaveCount(2)
    const download = p.waitForEvent("download")
    await button(p, "下载原件").click()
    const file = await download
    expect(file.suggestedFilename()).toBe("remittance.txt")
    const bytes = []
    for await (const part of await file.createReadStream()) bytes.push(part)
    expect(Buffer.concat(bytes).toString()).toEqual(source)
    const balance = async (id: number) => (await currentRecord(p, "/bills/" + id)).balance
    expect(await balance(a.bill.id)).toBe("145.81")
    expect(await balance(b.bill.id)).toBe("145.81")
    await open(p, "登记实际到账", { reference: token, evidence: "核对银行日终流水 " + token })
    await save(p, "确认到账并核销")
    await expect(p.locator(".rn-detail")).toContainText("核对银行日终流水")
    expect(await balance(a.bill.id)).toBe("0.00")
    expect(await balance(b.bill.id)).toBe("140.41")
    await p.locator(".rm-jobs").first().locator("a").first().click()
    await expect(p).toHaveURL(new RegExp("/bills/" + a.bill.id + "$"))
  } finally {
    await reviewer.close()
  }
})

test("correct an ambiguous email on a phone in English and return it internally", async ({
  page: p,
  add,
  browser,
}) => {
  const reviewer = await colleague(browser, add, "accountant")
  try {
    const a = await invoiced(add, reviewer)
    const token = "BR-" + unique()
    await p.goto("/receipts")
    await p.setViewportSize({ width: 375, height: 760 })
    await button(p, "个人菜单").click()
    await button(p, "English").click()
    await open(p, "Read payment advice")
    const d = dialog(p)
    const fits = async () =>
      expect(await d.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
    await field(d, "file").setInputFiles({
      name: "advice.eml",
      mimeType: "message/rfc822",
      buffer: Buffer.from(
        [
          "From: Treasury <cash@example.org>",
          "Subject: Payment ref: " + token,
          "Content-Type: text/plain; charset=utf-8",
          "",
          "Payer: " + a.party,
          "Paid on: " + day(),
          "Payment ref: WRONG",
          "Total: CAD 21.50",
          "Invoice: " + a.ref + " 21.50",
          "",
        ].join("\r\n"),
      ),
    })
    await fits()
    await button(d, "Read source").click()
    await expect(d.locator(".rm-warnings")).toContainText("Multiple readings")
    await expect(field(d, "reference")).toHaveValue("")
    await d.locator(".rm-marks summary").click()
    await expect(d.locator(".rm-marks")).toContainText(token)
    await fits()
    await fill(d, { reference: token, evidence: "Checked account and email subject" })
    await button(d, "Review allocations").click()
    await expect(d.locator(".rm-proposal")).toContainText("Adjusted by reviewer")
    await expect(d.locator(".rm-summary")).toContainText(a.ref)
    await fits()
    await d.getByRole("checkbox").check()
    await save(p, "Record for review")
    await expect(p.locator(".rm-capture")).toContainText("Checked account and email subject")
    await p.reload()
    await expect(p.locator(".rn-detail")).toContainText("advice.eml")
    await fit(p)
    await open(p, "Return notice", { evidence: "Checked statement", reply: "No matching payment" })
    await expect(d).toContainText("Internal return reason")
    await save(p, "Return")
    await expect(p.locator(".rn-detail")).toContainText("No matching payment")
    expect((await currentRecord(p, "/bills/" + a.bill.id)).balance).toBe("145.81")
    await fit(p)
  } finally {
    await reviewer.close()
  }
})
