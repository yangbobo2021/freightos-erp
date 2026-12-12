// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  open,
  field,
  fill,
  save,
  lookup,
  button,
  dialog,
  fit,
  colleague,
  peerAccess,
} from "./support"
import { setupSite } from "./warehouse"

test("price warehouse days, post standalone AR and match a receipt", async ({
  page: p,
  add,
  browser,
}) => {
  const { id, product, contract, pick } = await setupSite(add)
  const evidence = "Billed by close of local day"
  const entry = await add("work/stock-opening/0/new", {
    contract: contract.id,
    reference: id,
    at: day(-6) + "T23:50:00+08:00",
    items: [{ product: product.id, bin: pick.id, batch: id, quantity: 4 }],
    evidence,
  })
  const manager = await colleague(browser, add, "manager")
  try {
    const approve = await peerAccess(manager)
    await approve(entry.link.slice(1) + "/review", { decision: "accept", evidence }, entry.version)
    await p.goto("/work/storage-prices")
    await open(p, "新建仓储价表", {
      reference: id,
      start: day(-10),
      end: day(30),
      "items-0-code": "ST",
      "items-0-rate": "2.5",
      "items-0-free_days": "2",
      evidence,
    })
    await field(dialog(p), "currency").selectOption("CNY")
    await field(dialog(p), "items-0-service").selectOption("closing")
    await field(dialog(p), "items-0-basis").selectOption("unit")
    await lookup(p, "contract", id)
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待审")
    await manager.goto(p.url())
    await open(manager, "复核启用", { evidence })
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await p.goto("/work/storage-bills")
    await open(p, "计算仓储费用", { start: day(-6), end: day(-2) })
    await lookup(p, "tariff", id)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("CNY 30.00")
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), { evidence })
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    const bill = p.url()
    await manager.goto(bill)
    await open(manager, "复核对账", { evidence })
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await p.reload()
    await open(p, "登记账单", { invoice: "WH-" + id, due: day(7), evidence })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已登记")
    await p.setViewportSize({ width: 390, height: 844 })
    await fit(p)
    await p.locator('.work-block a[href^="/charges/"]').first().click()
    await expect(p.locator("main")).toContainText("独立服务")
    await expect(p.locator('a[href*="/shipments/null"]')).toHaveCount(0)
    await open(p, "登记收款", { reference: "PAY-" + id, paid_on: day(), amount: "10.50" })
    await save(p)
    await expect(p.locator("main")).toContainText("19.50")
    await fit(p)
    await p.getByRole("link", { name: /来源单据/ }).click()
    await expect(p).toHaveURL(bill)
  } finally {
    await manager.close()
  }
})
