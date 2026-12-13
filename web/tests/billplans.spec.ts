// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  open,
  save,
  fit,
  dialog,
  field,
  unique,
  type Add,
  colleague,
  peerAccess,
  currentRecord,
  link,
} from "./support"
import { day } from "../src/labels"

async function setup(add: Add, review: Add, direction: "AR" | "AP") {
  const party = "Sun Arch " + unique()
  const customer = await add("customers", { name: party })
  const job = await add("shipments", {
    origin: "CNPVG",
    destination: "ATVIE",
    mode: "air",
    equipment: "LOOSE",
    quantity: 1,
    customer: customer.id,
  })
  const charge = await add("charges", {
    shipment: job.id,
    item: "Agency",
    amount: "120.50",
    direction,
    currency: "USD",
    party,
  })
  const draft = await add("bills", {
    issue_on: day(-8),
    due_on: day(-3),
    reference: "B" + unique(),
    evidence: "Signed original",
    lines: [
      { charge: charge.id, version: charge.version, amount: "127.50", reason: "Storage difference" },
    ],
    submit: true,
  })
  const bill = await review("bills/" + draft.id + "/approve", {}, draft.version)
  return { bill, party, charge, job }
}

test("Review a payable from the daily queue, request approval and revisit the booked payment", async ({
  page: p,
  browser,
  add,
}) => {
  const peer = await colleague(browser, add, "accountant")
  try {
    const act = await peerAccess(peer)
    const { bill, party, job } = await setup(add, act, "AP")
    await p.goto("/decisions?group=money&q=" + encodeURIComponent(party))
    await button(p.locator(".agenda-detail"), "研判账单").click()
    await expect(p.locator(".ledger-explain")).toContainText("差额")
    await expect(p.locator(".ledger-sums")).toContainText("7.00")
    await expect(p.locator(".ledger-history")).toContainText("样本不足")
    const path = new URL(p.url()).pathname
    await p.goto("/bills/" + bill.id)
    await link(p, "查看账单方案").click()
    await expect(p).toHaveURL(path)
    await open(p, "准备付款申请", { reason: "已核对附加仓租和税项", evidence: "承运人回执" })
    await expect(dialog(p)).toContainText(job.number)
    await expect(dialog(p)).toContainText("127.50")
    await field(dialog(p), "verified").check()
    await save(p, "提交付款申请")
    const proof = p.locator(".bill-conclusion")
    await expect(proof).toContainText("待复核")
    const payout = (await currentRecord(p, "/briefs/" + path.split("/").pop())).payout
    const order = await currentRecord(p, "/funds/" + payout)
    expect(order.state).toBe("review")
    const signed = await act(
      "funds/" + payout + "/decide",
      { approve: true, opinion: "Checked against invoice" },
      order.version,
    )
    await add(
      "funds/" + payout + "/record",
      { paid_on: day(), amount: "127.50", reference: "BANK-" + unique(), evidence: "Bank statement" },
      signed.version,
    )
    await p.setViewportSize({ width: 375, height: 814 })
    await button(p, "更新成效依据").click()
    await expect(proof).toContainText("已结清")
    await expect(proof).toContainText("已登记")
    await fit(p)
    await proof.locator('a[href^="/funds/"]').click()
    await expect(p).toHaveURL("/funds/" + payout)
    const related = p.locator(".plan-links")
    await related.locator("summary").click()
    await expect(related.locator("a")).toHaveAttribute("href", path)
    await expect(related.locator("li")).toContainText("生成本记录")
    await fit(p)
    await related.locator("a").click()
    await expect(proof).toContainText("已结清")
    await p.goto("/bills/" + bill.id)
    await related.locator("summary").click()
    await expect(related.locator("a")).toHaveAttribute("href", path)
    await expect(related.locator("li")).toContainText("账单研判")
    await expect(related.locator("li")).toContainText("V1")
    await fit(p)
  } finally {
    await peer.close()
  }
})

test("Review the full AR account, record the actual promise, then track partial receipts from a phone", async ({
  page: p,
  browser,
  add,
}) => {
  const peer = await colleague(browser, add, "finance")
  try {
    const { bill, party, charge } = await setup(add, await peerAccess(peer), "AR")
    await p.setViewportSize({ width: 375, height: 812 })
    await p.goto("/bills/" + bill.id)
    await button(p, "研判账单").click()
    await p.locator(".ledger-message summary").click()
    await expect(p.locator(".ledger-message")).toContainText(party)
    await expect(p.locator(".ledger-message")).toContainText("USD 127.50")
    await fit(p)
    await p.locator(".ledger-choices label").filter({ hasText: "登记客户付款承诺" }).click()
    await open(p, "登记客户付款承诺", {
      next_on: day(1),
      pay_by: day(3),
      promised: "90",
      evidence: "客户书面回复",
      reason: "已与客户约定分批付款",
    })
    await field(dialog(p), "channel").selectOption("email")
    await field(dialog(p), "contacted").check()
    await save(p, "确认登记")
    const promise = p.locator(".bill-conclusion .bill-promise")
    await expect(promise).toContainText("待兑现")
    const c = await currentRecord(p, "/charges/" + charge.id)
    await add("remittances", {
      amount: "50",
      reference: "WIRE" + unique(),
      paid_on: day(),
      items: [{ charge: c.id, amount: "50", version: c.version }],
    })
    await p.reload()
    await expect(promise).toContainText("部分兑现")
    await expect(promise).toContainText("未兑现 40.00")
    await expect(p.locator(".bill-conclusion")).toContainText("77.50")
    await open(p, "准备后续方案", { reason: "有部分实际到账" })
    await save(p, "准备后续方案")
    await expect(p.locator(".ledger-explain")).toContainText("只收到部分")
    await expect(p.locator(".ledger-message")).toHaveCount(0)
    await expect(p.locator(".ledger-choices label.picked")).toContainText("登记下次核对时间")
    await fit(p)
  } finally {
    await peer.close()
  }
})

test("An accountant can paste a supplier bill at workbench and review it without an accidental enquiry", async ({
  page: p,
  browser,
  add,
}) => {
  const peer = await colleague(browser, add, "accountant")
  try {
    const { bill } = await setup(add, await peerAccess(peer), "AP")
    const count = (await currentRecord(p, "/briefs")).count
    await peer.goto("/studio")
    await field(peer, "instruction").fill(bill.number)
    await expect(peer.locator(".goal-kind option:checked")).toContainText("核对账单")
    await expect(peer.locator(".goal-kind option[value='mail']")).toHaveCount(0)
    await button(peer.locator(".plan-box"), "查询").click()
    const assistant = dialog(peer)
    await expect(assistant.locator(".answer")).toContainText("127.50")
    expect((await currentRecord(p, "/briefs")).count).toBe(count)
    await button(assistant, "研判账单").click()
    await expect(peer).toHaveURL(/studio\/\d+$/)
    await expect(peer.locator(".ledger-sums")).toContainText("7.00")
    expect((await currentRecord(p, "/bills/" + bill.id)).state).toBe("issued")
    await fit(peer)
  } finally {
    await peer.close()
  }
})
