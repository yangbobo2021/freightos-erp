// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import {
  test,
  unique,
  open,
  fill,
  button,
  dialog,
  field,
  save,
  fit,
  colleague,
  peerAccess,
  type Add,
} from "./support"
import { day } from "../src/labels"

async function source(add: Add, direction = "AR") {
  const party = "Tideway " + unique()
  const client = await add("customers", { name: party })
  const fees = []
  for (const tag of ["A", "B"]) {
    const job = await add("shipments", {
      customer: client.id,
      origin: "CNSHA",
      destination: "NLRTM",
      equipment: "20GP",
      quantity: 1,
      reference: tag + unique(),
    })
    fees.push(
      await add("charges", {
        shipment: job.id,
        party,
        direction,
        currency: "USD",
        item: "Handling " + tag,
        amount: "35.00",
      }),
    )
  }
  return { party, fees }
}
async function bank(p: Page, code: string, value: string) {
  const d = dialog(p)
  await field(d, "bank_currency").selectOption(code)
  await fill(d, {
    bank_amount: value,
    reference: "Bank-" + unique(),
    terms: "Client signed terms",
    evidence: "Slip 041",
  })
  await button(d, "核对两端金额").click()
  await expect(d.locator(".cross-summary")).toBeVisible()
}
async function confirm(p: Page) {
  await field(dialog(p), "checked").check()
  await save(p, "确认异币核销")
  await expect(p).toHaveURL(/\/remittances\/\d+$/)
  await expect(p.locator("body")).toContainText("Slip 041")
}

test("apply a yen receipt to two USD jobs and reverse both native legs together", async ({
  page: p,
  add,
}) => {
  const { party, fees } = await source(add)
  for (const r of fees)
    await add(
      "charges/" + r.id + "/invoice",
      { invoice: "FO-" + unique(), issue_on: day(), due_on: day(3) },
      r.version,
    )
  await p.goto("/aging?direction=AR&currency=USD&party=" + encodeURIComponent(party))
  const rows = p.locator(".open-account tbody tr")
  await expect(rows).toHaveCount(2)
  for (const row of await rows.all()) await row.getByRole("checkbox").check()
  await open(p, "异币收付")
  await bank(p, "JPY", "9001")
  await expect(dialog(p).locator("tbody")).toContainText("4,501")
  await expect(dialog(p).locator("tbody")).toContainText("4,500")
  await p.setViewportSize({ width: 375, height: 770 })
  await fit(p)
  await expect.poll(() => dialog(p).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThan(2)
  await button(dialog(p), "返回修改").click()
  await expect(field(dialog(p), "bank_amount")).toHaveValue("9001")
  await field(dialog(p), "bank_amount").fill("9003")
  await button(dialog(p), "核对两端金额").click()
  await expect(dialog(p).locator(".cross-summary")).toContainText("JPY 9,003")
  await confirm(p)
  const transfer = p.url()
  await expect(p.locator("dl").first()).toContainText("USD 70.00")
  await expect(p.locator("tbody")).toContainText("JPY 4,502")
  await fit(p)
  await p.goto("/charges/" + fees[0].id)
  await expect(p.getByText(/银行分摊.*4,502/)).toBeVisible()
  await expect(button(p, "冲销流水")).toHaveCount(0)
  await p.setViewportSize({ width: 1380, height: 900 })
  await p.goto(
    "/statements?direction=AR&currency=JPY&party=" +
      encodeURIComponent(party) +
      "&from_on=" +
      day() +
      "&as_of=" +
      day(),
  )
  await expect(p.locator(".period-book").first()).toContainText("JPY 9,003")
  await expect(p.locator(".period-paper")).toContainText("异币银行收付")
  await p.goto(transfer)
  await open(p, "冲销整笔流水", { reason: "Fully returned" })
  await expect(dialog(p)).toContainText("JPY 9,003 / USD 70.00")
  await save(p, "确认冲销")
  await expect(p.locator("dl").first()).toContainText("JPY 0")
  await expect(p.locator("dl").first()).toContainText("USD 0.00")
  await p.goto("/charges/" + fees[1].id)
  await open(p, "异币收付")
  await dialog(p).locator(".settle-items input").fill("10.07")
  await bank(p, "KWD", "2.891")
  await expect(dialog(p).locator(".cross-summary")).toContainText("USD 10.07")
  await confirm(p)
  await expect(p.locator("dl").first()).toContainText("KWD 2.891")
})

test("switch from a grouped bill without accidentally submitting its original bank form", async ({
  page: p,
  add,
  browser,
}) => {
  const { fees } = await source(add)
  const peer = await colleague(browser, add, "accountant")
  try {
    const draft = await add("bills", {
      issue_on: day(),
      due_on: day(9),
      submit: true,
      lines: fees.map((r) => ({ charge: r.id, version: r.version, amount: "35.00" })),
    })
    await (
      await peerAccess(peer)
    )("bills/" + draft.id + "/approve", {}, draft.version)
    await p.goto("/bills/" + draft.id)
    await open(p, "按账单核销", { amount: "50", reference: "Initial-" + unique() })
    await button(dialog(p), "核对分配").click()
    const recorded: string[] = []
    p.on("request", (r) => {
      if (r.method() === "POST" && r.url().includes("/api/remittances/"))
        recorded.push(new URL(r.url()).pathname)
    })
    await button(dialog(p), "异币收付").click()
    await bank(p, "CNY", "360")
    expect(recorded).toEqual(["/api/remittances/exchange-preview/"])
    await confirm(p)
    expect(recorded).toEqual(["/api/remittances/exchange-preview/", "/api/remittances/exchange/"])
    await expect(p.locator("tbody")).toContainText("CNY 252.00")
    await p.goto("/bills/" + draft.id)
    await expect(p.locator(".bill-facts")).toContainText("USD 20.00")
    await expect(p.getByText(/银行分摊.*108.00/)).toBeVisible()
  } finally {
    await peer.close()
  }
})

test("apply a reviewed supplier request using actual foreign cash and the exact approved allocation", async ({
  page: p,
  add,
  browser,
}) => {
  const { fees } = await source(add, "AP")
  const raw = fees[0]
  const c = await add(
    "charges/" + raw.id + "/invoice",
    { invoice: "VI-" + unique(), issue_on: day(), due_on: day(4) },
    raw.version,
  )
  const peer = await colleague(browser, add, "accountant")
  try {
    await add("team", { action: "payment_review", active: true, reason: "AP proof" })
    const order = await add("funds", {
      kind: "payment",
      amount: "24.00",
      reason: "Tariff",
      evidence: "Supplier invoice",
      planned_on: day(),
      items: [{ charge: c.id, version: c.version, amount: "24.00" }],
    })
    await p.goto("/charges/" + raw.id)
    await expect(p.locator(".heading")).toContainText(raw.number)
    await expect(button(p, "异币收付")).toHaveCount(0)
    await peer.goto("/funds/" + order.id)
    await open(peer, "批准申请", { opinion: "Confirmed amount" })
    await save(peer, "批准申请")
    await p.goto("/funds/" + order.id)
    await open(p, "异币收付")
    await expect(dialog(p).locator(".settle-items")).toHaveCount(0)
    await bank(p, "CNY", "172")
    await expect(dialog(p).locator(".cross-summary")).toContainText("USD 24.00")
    await confirm(p)
    await p.goto("/funds/" + order.id)
    await expect(p.locator(".heading .bill-tag")).toHaveText("已登记")
    await expect(p.locator("body")).toContainText("银行实付 · CNY 172.00")
  } finally {
    await add("team", { action: "payment_review", active: false, reason: "Restore payment policy" })
    await peer.close()
  }
})
