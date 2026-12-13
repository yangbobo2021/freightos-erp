// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, field, open, dialog, button, colleague, save, fill, fit } from "./support"
import { pair, selectAgent } from "./office"

test("Two offices agree on a reduced scope before either can transfer freight", async ({
  page,
  add,
  browser,
}) => {
  const { id, a, b } = await pair(page, add)
  const p = await colleague(browser, a, "manager"),
    r = await colleague(browser, b, "manager")
  try {
    await p.goto("/handover")
    await open(p, "发起授权", { target: "BA" + id, until: "2038-12-31" })
    await field(dialog(p), "country").selectOption("US")
    await selectAgent(p, "西岸代理")
    for (const value of ["ocean", "air", "master", "references", "progress"])
      await dialog(p)
        .locator('input[value="' + value + '"]')
        .check()
    await button(dialog(p), "发起授权").click()
    const code = await dialog(p).getByLabel("邀请核对码").inputValue()
    await button(dialog(p), "关闭").last().click()
    await r.setViewportSize({ width: 390, height: 844 })
    await r.goto("/handover")
    await open(r, "接收邀请", { code })
    await button(dialog(r), "核对邀请").click()
    await expect(dialog(r)).toContainText("杨浦 " + id)
    await selectAgent(r, "上海始发代理")
    await dialog(r).locator('input[value="references"]').uncheck()
    await fill(dialog(r), { evidence: "当地主管核对原件" })
    await save(r, "同意并送审")
    await expect(r.locator("article.xl-line")).toContainText("待发方核准")
    await fit(r)
    await button(p, "刷新授权").click()
    await open(p, "核准", { evidence: "回拨分公司经理核准" })
    await expect(dialog(p).locator(".xl-scope").first()).not.toContainText("客户参考号")
    await save(p, "核准交接授权")
    await expect(p.locator("article.xl-line")).toContainText("已生效")
    await button(r, "刷新授权").click()
    await expect(r.locator("article.xl-line")).toContainText("已生效")
    await open(r, "终止", { evidence: "合约到期" })
    await save(r, "终止授权")
    await button(p, "刷新授权").click()
    await expect(p.locator("article.xl-line")).toContainText("已终止")
  } finally {
    await p.close()
    await r.close()
  }
})
