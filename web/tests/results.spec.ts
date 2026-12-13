// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { button, currentRecord, dialog, field, fit, open, save, test, unique } from "./support"

test("Compare the accepted air plan against live payments, then revisit the original assessment after a reversal", async ({
  page: p,
  add,
}) => {
  const client = await add("customers", { name: "物流成效 " + unique() })
  const lane = {
    mode: "air",
    direction: "export",
    origin: "CNPVG",
    destination: "DKCPH",
    category: "general",
    equipment: "LOOSE",
  }
  const mail = await add("inbox", { subject: "成效核验 " + unique(), body: "空运报价 100 kg to CPH" })
  await add(
    "inbox/" + mail.id + "/review",
    {
      customer: client.id,
      fields: {
        ...lane,
        goods: "样品",
        packages: "4",
        quantity: "1",
        weight: "100",
        volume: "0.50",
        deliver_by: day(7),
      },
    },
    mail.version,
  )
  const rate = await add("rates", {
    ...lane,
    carrier: "Transit Air " + unique(),
    currency: "USD",
    buy: "1.10",
    sell: "2.50",
    basis: "chargeable",
    increment: "0.5",
    transit_days: 3,
    valid_from: day(),
    valid_until: day(12),
  })
  const plan = await add("briefs", { source: mail.id, strategy: "speed" })
  const path = "/studio/" + plan.id
  const initial = await currentRecord(p, "/briefs/" + plan.id)
  expect(initial.brief.offers.map((v: { number: string }) => v.number)).toContain(rate.number)
  await p.goto(path)
  await button(p, "生成待审报价").click()
  await save(p)
  const proof = p.locator(".effect-body>.effect-proof")
  await expect(proof).toContainText("按推荐执行")
  const draft = await currentRecord(p, "/briefs/" + plan.id)
  const quote = "quotes/" + draft.quote
  const approved = await add(quote + "/review", { decision: "approved" }, 1)
  const job = await add(quote + "/accept", { evidence: "Written approval" }, approved.version)
  await p.reload()
  await expect(proof).toContainText("已成交")
  await proof.locator(".effect-money summary").click()
  await expect(proof).toContainText("仍有预估或未清")
  await expect(proof).toContainText("140.00")
  const ar = proof.locator(".effect-refs a").filter({ hasText: "AR" })
  const ref = (await ar.getAttribute("href"))!.slice(1)
  const invoiced = await add(ref + "/invoice", { invoice: "FP" + unique(), due_on: day(-1) }, 1)
  await add(
    ref + "/pay",
    { amount: "111.00", paid_on: day(), reference: "Cash-" + unique() },
    invoiced.version,
  )
  await button(p, "更新成效依据").click()
  await expect(proof).toContainText("139.00")
  await open(p, "记录复盘", { comment: "客户已付部分款项，按承诺日核对余款。" })
  await field(dialog(p), "verdict").selectOption("partial")
  await field(dialog(p), "reason").selectOption("payment")
  await save(p, "保存复盘")
  await expect(p.locator(".effect-review")).toContainText("部分达到")
  const live = await currentRecord(p, "/" + ref)
  await add(
    ref + "/reverse",
    { payment: live.payments[0].id, reason: "Bank reversal notice" },
    live.version,
  )
  await p.setViewportSize({ width: 375, height: 820 })
  await p.reload()
  await expect(p.locator(".effect-body")).toContainText("最近复盘后，业务依据已有变化")
  await p.locator(".effect-review summary").first().click()
  await proof.locator("summary").click()
  await p.locator(".effect-review .effect-money summary").click()
  await expect(p.locator(".effect-review .effect-money")).toContainText("139.00")
  await expect(proof.locator(".effect-money")).toContainText("250.00")
  await expect(proof.locator(".effect-money")).not.toContainText("139.00")
  await fit(p)
  await open(p, "记录复盘", { comment: "原核销已撤回，请核查新回单。" })
  await field(dialog(p), "verdict").selectOption("missed")
  await field(dialog(p), "reason").selectOption("payment")
  await save(p, "保存复盘")
  await expect(p.locator(".effect-review")).toHaveCount(2)
  await expect(button(p, "更正复盘")).toBeVisible()
  await fit(p)
  await p.goto("/studio")
  await p.getByRole("link", { name: "建议成效分析" }).click()
  await open(p, "筛选", { q: plan.number })
  await expect(field(dialog(p), "q")).toHaveValue(plan.number)
  await save(p, "应用筛选")
  await p.getByLabel("分组维度").selectOption("assessment")
  await p.getByLabel("分析指标").selectOption("conversion")
  await expect(p.locator(".mt-rank").filter({ hasText: "未达预期" })).toBeVisible()
  await expect(p.locator(".mt-chips")).toContainText(plan.number)
  await expect(p).toHaveURL(new RegExp("q=" + plan.number))
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
  await expect(p.locator(".mt-kpis [aria-pressed=true] b")).toContainText("100")
  await button(p, "核对").click()
  await expect(dialog(p)).toContainText("收付")
  await expect(dialog(p)).toContainText(draft.quote_number)
  await fit(p)
  await dialog(p)
    .locator('a[href="' + path + '"]')
    .click()
  await expect(p.locator(".effect-review")).toHaveCount(2)
  const trace = p.locator(".plan-links")
  for (const [target, description] of [
    ["/inbox/" + mail.id, "委托研判"],
    ["/" + quote, "生成本记录"],
    ["/shipments/" + job.id, "成交报价来源"],
  ]) {
    await p.goto(target)
    await trace.locator("summary").click()
    await expect(trace.locator("a")).toHaveAttribute("href", path)
    await expect(trace.locator("a")).toContainText(description)
    await expect(trace.locator("a")).toContainText("未达预期")
    await expect(trace.locator("a")).toContainText(plan.number)
    await fit(p)
    expect(await trace.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1)
  }
  await trace.locator("a").click()
  await expect(p.locator(".effect-review")).toHaveCount(2)
  await expect(proof.locator(".effect-money")).toContainText("250.00")
})
