// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, button, dialog, field, save, colleague, peerAccess, fit, fill } from "./support"
import { railway, railOrder, wayJob, afterHours, verification } from "./rail"

test("ship cargo balances by rail, keep the receipt and read its frozen version", async ({
  page: p,
  browser,
  add,
}) => {
  const lead = await colleague(browser, add, "manager")
  try {
    const setup = await railway(add, await peerAccess(lead))
    const { id } = setup
    const job = await wayJob(add, setup)
    const order = await railOrder(add, setup, job)
    await p.goto(order.link)
    await open(p, "从余量备货", { mark: "K" + id })
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p).getByRole("table", { name: "可用货项" })).toContainText("20000")
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), { "items-0-packing": "Cases", ...verification })
    await save(p)
    await expect(p.getByRole("table", { name: "批次与货项" })).toContainText("K" + id)
    const event = (n: number, reference: string) => ({
      at: afterHours(n).slice(0, 16),
      counterparty: "Rail agent",
      reference,
      ...verification,
    })
    await open(p, "登记交运申请", event(-9, "OUT" + id))
    await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await save(p)
    await p.setViewportSize({ width: 390, height: 850 })
    await open(p, "登记承运回复", event(-8, "CF" + id))
    await field(dialog(p), "decision").selectOption("confirm")
    await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await save(p)
    await expect(p.getByRole("table", { name: "委托往来" })).toContainText("CF" + id)
    await expect(p.locator("h1 .badge")).toHaveText("已受理")
    await fit(p)
    const download = p.waitForEvent("download")
    await p.getByText("交运清单与回复记录", { exact: true }).click()
    expect((await download).suggestedFilename()).toContain(order.number)
  } finally {
    await lead.close()
  }
})
