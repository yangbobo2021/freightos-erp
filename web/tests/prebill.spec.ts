// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, dialog, field, fit, open, save, colleague, currentRecord } from "./support"
import { signedDelivery } from "./signed"
import { day } from "../src/labels"

test("Review selected unbilled air freight, hand over to finance, defer one line and follow actual posting", async ({
  page: p,
  add,
  browser,
}) => {
  const { client, job, first, second, report } = await signedDelivery(add)
  const accountant = await colleague(browser, add, "accountant")
  try {
    const who = (await (await accountant.request.get("/api/session/")).json()).user.username
    await p.goto(report)
    await expect(p.locator(".ar-launch")).toContainText("USD 1,105.11")
    await button(p, "分析待开费用").click()
    await expect(p.locator(".ar-decision")).toContainText("同户样本不足")
    await expect(p.locator(".ar-decision")).toContainText(job.number)
    await expect(button(p, "核对草稿")).toBeEnabled()
    const path = p.url()
    await open(p, "移交方案", { reason: "请核对核准结算周期与税额" })
    const list = field(dialog(p), "recipient")
    const id = await list.locator("option").filter({ hasText: who }).getAttribute("value")
    expect(id).toBeTruthy()
    await list.selectOption(id!)
    await save(p, "移交方案")
    await expect(button(p, "核对草稿")).toHaveCount(0)
    await accountant.goto(path)
    await accountant.getByLabel("办理 " + second.number).uncheck()
    await accountant.getByLabel("内含税 " + first.number).fill("861.00")
    await expect(button(accountant, "核对草稿")).toBeDisabled()
    await accountant.getByLabel("内含税 " + first.number).fill("60.11")
    await expect(accountant.locator(".ar-prepare")).toContainText("USD 860.11")
    await fit(accountant)
    await accountant.setViewportSize({ width: 375, height: 830 })
    await fit(accountant)
    await button(accountant, "核对草稿").click()
    await expect(dialog(accountant)).toContainText("USD 800.00")
    await expect(dialog(accountant)).toContainText("USD 60.11")
    await expect(dialog(accountant)).toContainText("本次暂留 1")
    await dialog(accountant).locator("summary").click()
    await expect(dialog(accountant)).toContainText(first.number)
    await expect(dialog(accountant)).not.toContainText(second.number)
    await fit(accountant)
    await field(dialog(accountant), "evidence").fill("Matched the signed schedule")
    await dialog(accountant).getByRole("checkbox").check()
    await save(accountant, "生成草稿")
    await expect(accountant.locator(".run-bill")).toHaveCount(1)
    await expect(accountant.getByRole("link", { name: /方案与复盘/ })).toHaveAttribute(
      "href",
      new URL(path).pathname,
    )
    await accountant.locator(".run-bill").getByRole("link").click()
    await open(accountant, "送交复核")
    await save(accountant, "送交复核")
    await expect(accountant.locator(".bill-tag")).toContainText("待复核")
    await expect(button(accountant, "复核并入账")).toHaveCount(0)
    await p.goto(accountant.url())
    await open(p, "复核并入账")
    await save(p, "复核并入账")
    await expect(p.locator(".bill-tag")).toHaveText("已开立")
    await p.goto(path)
    await expect(p.locator(".advice-run")).toContainText("原始行已入账 1 / 1")
    await expect(p.locator(".advice-run")).toContainText("USD 860.11")
    await button(p, "建议有效").click()
    // Hold the next plan read so the updated results reach the older page first.
    const endpoint = "**/api/briefs/" + new URL(path).pathname.split("/").at(-1) + "/"
    let unblock!: () => void
    const blocked = new Promise<void>((done) => {
      unblock = done
    })
    await p.route(
      endpoint,
      async (route) => {
        await blocked
        await route.continue()
      },
      { times: 1 },
    )
    try {
      await save(p)
      await expect(p.locator(".effect-body")).toContainText("方案版本已变化")
      await expect(button(p, "记录复盘")).toBeDisabled()
    } finally {
      unblock()
    }
    await expect(button(p, "记录复盘")).toBeEnabled()
    await expect(p.locator(".effect-body")).toContainText("有效")
    await open(p, "记录复盘", { comment: "国际运费已核准，暂留提货费。" })
    await field(dialog(p), "verdict").selectOption("partial")
    await field(dialog(p), "reason").selectOption("scope")
    await save(p, "保存复盘")
    await expect(p.locator(".effect-review")).toContainText("部分达到")
    await p.goto(report)
    await expect(p.locator(".ar-launch")).toContainText("USD 245.00")
    expect((await currentRecord(p, "/charges/" + second.id)).state).toBe("estimated")
    await p.goto("/analytics?report=advice&metric=posted_share&f_kind=prebill&f_customer=" + client.id)
    await expect(p.locator(".mt-kpis")).toContainText("100.00")
    await fit(p)
  } finally {
    await accountant.close()
  }
})

test("Refresh expired delivery evidence and inspect linked drafts in English without duplicating them", async ({
  page: p,
  add,
}) => {
  const { first, second, report } = await signedDelivery(add, -3)
  await p.goto(report)
  await p.locator(".lang").click()
  await button(p, "Review unbilled AR").click()
  await expect(button(p, "Check drafts")).toBeEnabled()
  await p.setViewportSize({ width: 375, height: 820 })
  await fit(p)
  const bill = await add("bills", {
    lines: [{ charge: first.id, version: first.version, amount: "860.11" }],
    issue_on: day(),
    due_on: day(30),
  })
  await button(p, "Check drafts").click()
  await expect(button(dialog(p), "Back to list")).toBeVisible()
  await button(dialog(p), "Back to list").click()
  await p.reload()
  await expect(button(p, "Check drafts")).toHaveCount(0)
  await open(p, "Recalculate", { reason: "Reserved during a different review" })
  await save(p, "Recalculate")
  await expect(p.locator(".ar-prior")).toContainText(bill.number)
  await expect(p.locator(".ar-row")).toHaveCount(1)
  await expect(p.locator(".ar-row")).toContainText(second.number)
  await expect(button(p, "Check drafts")).toBeEnabled()
  await fit(p)
  await open(p, "Decline", { reason: "Account requested a different invoice date" })
  await save(p, "Confirm")
  await expect(button(p, "Check drafts")).toHaveCount(0)
})
