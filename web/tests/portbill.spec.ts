// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  field,
  dialog,
  open,
  fill,
  save,
  fit,
  lookup,
  unique,
  colleague,
  currentRecord,
  peerAccess,
} from "./support"
import { day } from "../src/labels"
import { pack } from "./fee-unit"

test("review one supplier original against container days and post after correction", async ({
  page: p,
  add,
  browser,
}) => {
  const id = unique()
  const us = await add("work/calendars/0/new", {
    code: "L" + id,
    name: "Los Angeles",
    country: "US",
    zone: "America/Los_Angeles",
    weekdays: "1234567",
    evidence: "Port calendar",
  })
  const code = "QHSU6578932"
  const { party, unit } = await pack(p, add, id, "USLAX", code, -36)
  const terms = {
    agreement: "LA " + id,
    rule: "DEM 9",
    location: "USLAX",
    calendar: us.id,
    flow: "import",
    currency: "USD",
    kind: "demurrage",
    start_event: "available",
    stop_event: "contract",
    start: day(-90),
    end: day(1),
    free: 2,
    steps: [{ until: 0, rate: "50.00" }],
    evidence: "Signed terms",
  }
  const rate = await add("work/time-tariffs/0/new", terms)
  const other = await colleague(browser, add, "manager")
  try {
    const review = await peerAccess(other)
    await review(
      rate.link.slice(1) + "/review",
      { decision: "active", evidence: "Check rate" },
      rate.version,
    )
    const a = await add("work/container-fees/0/new", {
      unit: unit.id,
      tariff: rate.id,
      side: "AP",
      regime: "fmc",
      price_date: day(-24),
      party: party.id,
      responsibility: "Agreement 3.2",
      authority: "Terms confirmed",
    })
    const path = a.link.slice(1)
    const dated = await add(
      path + "/anchors",
      {
        start: day(-26),
        start_proof: "Gate availability",
        end: day(-22),
        end_proof: "Discharge confirmation",
        evidence: "Pickup records",
      },
      a.version,
    )
    const suggestion = (await add(path + "/project", {}, dated.version)) as unknown as {
      preview: { options: { values: object }[] }
    }
    const submitted = await add(
      path + "/submit",
      { ...suggestion.preview.options[0].values, evidence: "Day sheet" },
      dated.version,
    )
    await review(
      path + "/review",
      { decision: "approved", evidence: "Posted dates checked" },
      submitted.version,
    )
    const invoice = "IN-" + id
    const packet = await add("payables", {
      text: [
        "供应商：Shore " + id,
        "Invoice No: " + invoice,
        "开票日期：" + day(-18),
        "Due date: " + day(15),
        "Currency: USD",
        "D-" + id + " | Demurrage | 150.00 | 0",
        "Grand total: USD 150.00",
        "Container #: " + code,
        "提单号：D-" + id,
        "Port of discharge: USLAX",
        "Agreement: " + terms.agreement,
        "费率条款号：" + terms.rule,
        "Free time: 2 calendar days",
        "免费起日：" + day(-26),
        "LFD: " + day(-25),
        "可提日：" + day(-26),
        "异议联系方式：billing@example.org",
        "Dispute URL: https://example.org/rules",
        "异议期：30天",
        "Resolution period: Within 30 days",
        "Charge period: " + day(-24) + " to " + day(-22) + " @ USD 50.00/day",
      ].join("\n"),
    })
    await p.goto(a.link)
    await expect(p.locator("h1 .badge")).toHaveText("待核原票")
    await open(p, "从应付原件核对")
    await lookup(p, "packet", packet.number)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText(invoice)
    await expect(dialog(p)).toContainText("原文行与候选值")
    await expect(dialog(p)).toContainText("Container #: " + code)
    await expect(
      dialog(p)
        .getByRole("row")
        .filter({ hasText: "Container #: " + code }),
    ).toContainText("8")
    await button(dialog(p), "核对方案").click()
    const form = dialog(p)
    await expect(field(form, "net")).toHaveValue("150.00")
    await expect(field(form, "invoice")).toHaveValue(invoice)
    await expect(field(form, "unit")).toHaveValue(code)
    await expect(field(form, "free_end")).toHaveValue(day(-25))
    await expect(field(form, "bands-0-first")).toHaveValue(day(-24))
    await expect(field(form, "bands-0-last")).toHaveValue(day(-22))
    await expect(field(form, "bands-0-rate")).toHaveValue("50.00")
    await expect(field(form, "liability")).toHaveValue("")
    await fill(form, {
      received: day(-17),
      liability: "Agreement 3.2",
      date_source: "Availability notice",
      conformity: "Compliance statement on page 2",
      changed: "Source header checked",
      evidence: "Statement received",
    })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("原票待核差异")
    await expect(button(p, "登记账单与分摊")).toHaveCount(0)
    const record = await currentRecord(p, a.link)
    expect(record.content.extra.inspection.issues).toEqual(["contribution"])
    await open(p, "从上次核对更正")
    await button(dialog(p), "查看方案").click()
    await button(dialog(p), "核对方案").click()
    await expect(field(dialog(p), "evidence")).toHaveValue("")
    await fill(dialog(p), {
      contribution: "Page 3 confirmed",
      changed: "Same with confirmed annex",
      evidence: "Checked annex",
    })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待复核入账")
    await other.goto(a.link)
    await expect(other.locator("main")).toContainText("Page 3 confirmed")
    await open(other, "登记账单与分摊", { evidence: "Reviewed original and annex" })
    await save(other)
    await expect(other.locator("h1 .badge")).toHaveText("已计费")
    await other.setViewportSize({ width: 375, height: 812 })
    await fit(other)
    await other
      .locator('main a[href="/payables/' + packet.id + '"]')
      .first()
      .click()
    await expect(other.locator("main")).toContainText("历史记录")
    await expect(other.locator("main")).toContainText("本版原票逐项核对相符")
    await expect(button(other, "归档")).toHaveCount(0)
    await fit(other)
    await other
      .locator('main a[href="' + a.link + '"]')
      .first()
      .click()
    await other.locator('main a[href^="/charges/"]').first().click()
    await expect(other.locator("main")).toContainText("150.00")
    await expect(other.locator("main")).toContainText(invoice)
    const charge = other.url()
    const payment = other.getByRole("link", { name: "申请付款", exact: true })
    await expect(payment).toBeVisible()
    await p.goto(a.link)
    await open(p, "登记异议或减免申请", {
      reference: "AP-CASE-" + id,
      filed: day(-10),
      raised: day(-8),
      amount: "20.00",
      subject: "Gate access",
      evidence: "Received a request",
    })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("异议中")
    await open(p, "登记办理经过", { attempted: day(-6), evidence: "Carrier call" })
    await save(p)
    await expect(p.locator("main")).toContainText("Carrier call")
    await other.reload()
    await expect(other.locator("main")).toContainText("账单异议处理中，暂停核销")
    await expect(payment).toHaveCount(0)
    await other.goto(a.link)
    await expect(other.locator("main")).toContainText("申请日在记录期限内")
    await fit(other)
    await open(other, "登记答复", {
      answered: day(-4),
      reduction: "0",
      evidence: "Access records checked",
    })
    await save(other)
    await expect(other.locator("h1 .badge")).toHaveText("已计费")
    await other.goto(charge)
    await expect(payment).toBeVisible()
  } finally {
    await other.close()
  }
})
