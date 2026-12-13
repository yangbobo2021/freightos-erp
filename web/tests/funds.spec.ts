// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import {
  test,
  button,
  link,
  field,
  dialog,
  fill,
  open,
  save,
  fit,
  unique,
  colleague,
  peerAccess,
  type Add,
} from "./support"
import { day } from "../src/labels"

async function source(add: Add) {
  const party = "Carrier " + unique()
  const customer = await add("customers", { name: "Cargo owner " + unique() })
  const job = await add("shipments", {
    customer: customer.id,
    origin: "CNSHA",
    destination: "NLRTM",
    equipment: "20GP",
    quantity: 1,
  })
  const fee = await add("charges", {
    shipment: job.id,
    party,
    currency: "EUR",
    direction: "AP",
    item: "Pickup",
    amount: "184.26",
  })
  return { party, fee, job }
}
async function approval(p: Page, peer: Page, amount: string) {
  await expect(p.locator(".heading .bill-tag")).toHaveText("待复核")
  await expect(button(p, "批准申请")).toHaveCount(0)
  await peer.goto(p.url())
  await open(peer, "批准申请", { opinion: "Proof checked" })
  await save(peer, "批准申请")
  await expect(peer.locator(".heading .bill-tag")).toHaveText("待登记")
  await p.reload()
  await open(p, "登记收付", { amount, reference: "WIRE-" + unique(), evidence: "Bank confirmation" })
  await save(p, "登记收付")
}

test("request a supplier payment from a reviewed bill with mandatory approval", async ({
  page: p,
  add,
  browser,
}) => {
  const { fee } = await source(add)
  const reviewer = await colleague(browser, add, "accountant")
  try {
    const draft = await add("bills", {
      issue_on: day(),
      due_on: day(20),
      reference: "B" + unique(),
      evidence: "Original",
      submit: true,
      lines: [{ charge: fee.id, version: fee.version, amount: "184.26" }],
    })
    await (
      await peerAccess(reviewer)
    )("bills/" + draft.id + "/approve", {}, draft.version)
    await p.goto("/settings")
    await open(p, "启用强制付款审批", { reason: "Company AP standard" })
    await save(p)
    await expect(button(p, "关闭强制付款审批")).toBeVisible()
    await p.goto("/bills/" + draft.id)
    await expect(button(p, "按账单核销")).toHaveCount(0)
    await open(p, "申请付款", { amount: "150", reason: "Contract payment", evidence: "Payment tariff" })
    await button(dialog(p), "核对分配").click()
    await expect(dialog(p).locator(".aggregate")).toContainText("34.26")
    await save(p, "提交付款申请")
    await approval(p, reviewer, "150")
    await expect(p.locator(".heading .bill-tag")).toHaveText("已登记")
    await p.locator("table a[href^='/remittances/']").first().click()
    await expect(p.locator("dl").first()).toContainText("EUR 150.00")
    await link(p, "已批付款 ↗").click()
    await expect(p.locator(".heading .bill-tag")).toHaveText("已登记")
    await p.goto("/bills/" + draft.id)
    await expect(p.locator(".bill-facts")).toContainText("34.26")
  } finally {
    await add("team", { action: "payment_review", active: false, reason: "Restore previous setting" })
    await reviewer.close()
  }
})

test("prepay from a job, match a later invoice, return a residual and reconcile cash", async ({
  page: p,
  add,
  browser,
}) => {
  const { job, party, fee } = await source(add)
  const peer = await colleague(browser, add, "manager")
  try {
    await p.goto("/shipments/" + job.id + "?tab=charges")
    await link(p, "资金申请").click()
    await open(p, "申请预收预付", { party, reason: "Booking", evidence: "Agreed deposit" })
    await field(dialog(p), "currency").selectOption("EUR")
    await fill(dialog(p), { amount: "200" })
    await save(p, "提交申请")
    await approval(p, peer, "200")
    await expect(p.locator(".heading .bill-tag")).toHaveText("待抵扣")
    const url = p.url()
    await add(
      "charges/" + fee.id + "/invoice",
      { invoice: "EXT" + unique(), issue_on: day(), due_on: day(30) },
      fee.version,
    )
    await open(p, "抵扣预款")
    await dialog(p)
      .getByLabel("选择 " + fee.number)
      .check()
    await fill(dialog(p), { evidence: "Original deposit clause" })
    await save(p, "确认抵扣")
    await expect(p.locator(".bill-facts")).toContainText("EUR 15.74")
    await p.setViewportSize({ width: 375, height: 780 })
    await fit(p)
    await p.locator("table a[href^='/remittances/']").last().click()
    await expect(p.locator("dl").first()).toContainText("EUR 0.00")
    await expect(p.locator("dl").first()).toContainText("EUR 184.26")
    await p.goto(url)
    await open(p, "申请退回", { reason: "Excess collected", evidence: "Agreement 701" })
    await fit(p)
    await save(p, "申请退回")
    await approval(p, peer, "15.74")
    await expect(p.locator(".heading .bill-tag")).toHaveText("已登记")
    await p.goto(url)
    await expect(p.locator(".heading .bill-tag")).toHaveText("已清分")
    await expect(p.locator(".bill-facts")).toContainText("EUR 0.00")
    await fit(p)
  } finally {
    await peer.close()
  }
})
