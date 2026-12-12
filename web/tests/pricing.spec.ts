// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, dialog, field, fill, fit, lookup, open, save, unique, colleague } from "./support"
import { day } from "../src/labels"

test("publish restricted terms with a second reviewer and carry the required service into a quote", async ({
  page: p,
  add,
  browser,
}) => {
  const code = unique()
  const client = await add("customers", { name: "Term " + code })
  const calendars = await Promise.all(
    ["CN", "DE"].map((country) =>
      add("work/calendars/0/new", {
        code: country + code,
        name: country + code,
        country,
        zone: country === "CN" ? "Asia/Shanghai" : "Europe/Berlin",
        weekdays: "1234567",
        evidence: "Shift calendar",
      }),
    ),
  )
  const pool = await add("work/allotments/0/new", {
    reference: "SEA-" + code,
    origin: "CNSHA",
    carrier: "Trans Sea " + code,
    equipment: "LCL",
    start: day(-2),
    end: day(40),
    total: 20,
    measure: "unit",
    segments: [{ service: "Line A", calendar: calendars[0].id, destination: "DEHAM", transit: 7 }],
    delivery: calendars[1].id,
    evidence: "Agreement",
  })
  await p.goto(pool.link)
  await open(p, "推算班次与备货", { ready: day(1), deadline: day(15) })
  await button(dialog(p), "查看方案").click()
  await expect(dialog(p).locator(".work-choice")).toContainText(day(8))
  await button(dialog(p), "关闭").last().click()
  await open(p, "分配客户配额", { reserved: "4", ceiling: "10", evidence: "Preferred" })
  await lookup(p, "customer", client.number)
  await save(p)
  await open(p, "提交协议价", { buy: "65", sell: "80", evidence: "Customer terms" })
  await dialog(p)
    .getByRole("group")
    .filter({ hasText: "同币种合约附加费" })
    .getByRole("button", { name: "添加行" })
    .click()
  await fill(dialog(p), {
    "extras-0-item": "Terminal fee",
    "extras-0-party": "Terminal A",
    "extras-0-buy": "12",
    "extras-0-sell": "15",
  })
  await save(p)
  await expect(p.locator(".work-block").filter({ hasText: "价表版本" })).toContainText("待审批")
  const manager = await colleague(browser, add, "manager")
  try {
    await manager.goto(p.url())
    await open(manager, "审批协议价", { evidence: "Approved" })
    await field(dialog(manager), "decision").selectOption("approve")
    await save(manager)
    await expect(manager.locator(".work-block").filter({ hasText: "价表版本" })).toContainText("有效")
  } finally {
    await manager.close()
  }
  await p.reload()
  await p
    .locator(".work-facts")
    .getByRole("link", { name: /^R[0-9]+/ })
    .click()
  await expect(p.getByText("Terminal fee", { exact: true })).toBeVisible()
  await open(p, "按此运价报价")
  await expect(field(dialog(p), "fee-0-item")).toBeDisabled()
  await expect(field(dialog(p), "fee-0-item")).toHaveValue("Terminal fee")
  await fill(dialog(p), { quantity: "2", ready_on: day(1), goods: "Books" })
  await save(p, "保存")
  await expect(p.locator("main")).toContainText("预计用量")
  await expect(p.locator("main")).toContainText("175.00")
  await fit(p)
})
