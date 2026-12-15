// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page, type Browser } from "@playwright/test"
import { test, button, dialog, fit, unique, colleague, peerAccess, type Add } from "./support"
import { day } from "../src/labels"

async function query(p: Page, words: string) {
  const panel = dialog(p)
  const input = panel.getByLabel("业务问题")
  await input.fill(words)
  const result = p.waitForResponse(
    (r) => r.url().endsWith("/api/assist/") && r.request().method() === "POST",
  )
  await input.press("Enter")
  const response = await result
  expect(response.ok(), (await response.text()).slice(0, 350)).toBeTruthy()
  return response.json()
}
export async function scene(browser: Browser, add: Add) {
  const party = "景澜科技 " + unique()
  const customer = await add("customers", { name: party, terms_days: 75 })
  const job = await add("shipments", {
    mode: "air",
    direction: "export",
    origin: "CNPVG",
    destination: "USLAX",
    customer: customer.id,
    incoterm: "DDP",
    equipment: "LOOSE",
    quantity: 1,
    weight: "410.5",
    reference: unique(),
    goods: "展示样机",
  })
  const reviewer = await colleague(browser, add, "accountant")
  try {
    const post = await peerAccess(reviewer)
    for (const side of ["AR", "AP"]) {
      const expense = side === "AP"
      const charge = await add("charges", {
        shipment: job.id,
        direction: side,
        amount: expense ? "700" : "1030",
        cost_stage: expense ? "destination" : "carriage",
        item: expense ? "门点派送" : "国际运费",
        party,
        currency: "USD",
      })
      const bill = await add("bills", {
        issue_on: day(),
        due_on: day(14),
        submit: true,
        ...(expense ? { reference: "AP-" + unique(), evidence: "Supplier final invoice" } : {}),
        lines: [
          {
            charge: charge.id,
            version: charge.version,
            amount: expense ? "970" : "1030",
            tax: expense ? "10" : "30",
            reason: "Excess distance",
          },
        ],
      })
      await post("bills/" + bill.id + "/approve", {}, bill.version)
    }
  } finally {
    await reviewer.close()
  }
  return job
}
async function capture(p: Page, key: string) {
  if (process.env.PORTFOLD_ACCEPTANCE_IMAGES === "1")
    await p.screenshot({ path: "../.local/companion-" + key + ".png", animations: "disabled" })
}
test("A spoken-style DDP profitability question becomes an editable and evidenced view", async ({
  page: p,
  add,
  browser,
}) => {
  const job = await scene(browser, add)
  await p.setViewportSize({ width: 1512, height: 940 })
  await p.goto("/shipments")
  await button(p, "打开助手").click()
  const result = await query(
    p,
    "今年中国出口美国、DDP、毛利率低于 5%、目的港费用超过原预估 20% 的空运业务",
  )
  expect(result.interaction.level).toBe(2)
  await expect(p).toHaveURL(/\/explore$/)
  const board = p.locator(".ex-page")
  await expect(board.locator(".ex-grid")).toContainText(job.number)
  await expect(board.locator(".ex-grid")).toContainText("4%")
  await button(board, "核对明细 " + job.number)
    .first()
    .click()
  await expect(board.locator(".ex-grid .ex-proof")).toContainText("700.00")
  await fit(p)
  await capture(p, "explore")
  await board
    .locator(".ex-chips")
    .getByRole("button", { name: /^目的地超支率/ })
    .click()
  await board.locator(".ex-edit input").fill("15")
  await button(board, "更新条件").click()
  await expect(board.locator(".ex-grid")).toContainText(job.number)
  const next = await query(p, "按目的地分组，汇总毛重，用柱状图展示")
  expect(JSON.stringify(next.interaction.view.definition.where)).toContain("15")
  await expect(board.locator(".ex-points")).toContainText("USLAX")
  await expect(board.locator(".ex-points")).toContainText("410.5")
  await button(dialog(p), "收起助手").click()
  await button(board, "列").click()
  await board.getByLabel("搜索字段").fill("账期")
  await board.locator(".ex-checks").getByRole("checkbox").first().check()
  await button(board, "收起配置").click()
  await expect(board.locator(".ex-grid")).toContainText("75")
  const download = p.waitForEvent("download")
  await button(board, "导出全量").click()
  expect((await download).suggestedFilename()).toMatch(/\.xlsx$/)
  await p.setViewportSize({ width: 375, height: 812 })
  await expect(board.locator(".ex-grid")).not.toBeVisible()
  await expect(board.locator(".ex-cards")).toContainText(job.number)
  await board
    .locator(".ex-cards")
    .getByLabel("选中 " + job.number)
    .check()
  await fit(p)
  await capture(p, "explore-mobile")
  await button(board, "核对选中记录").click()
  await expect(dialog(p).locator(".pf-evidence-nav")).toBeVisible()
  await expect(dialog(p)).toContainText(job.number)
  await fit(p)
})
test("The selected row follows manual sorting after the assistant opens air exports", async ({
  page: p,
  add,
}) => {
  const customer = await add("customers", { name: "峰屿 " + unique() })
  const job = await add("shipments", {
    mode: "air",
    direction: "export",
    origin: "CNPVG",
    destination: "USLAX",
    customer: customer.id,
    incoterm: "DDP",
    equipment: "LOOSE",
    quantity: 1,
    weight: "365",
    reference: unique(),
  })
  await p.goto("/explore")
  await button(p, "打开助手").click()
  await query(p, "打开空运出口单票，只显示编号、目的地、毛重")
  const board = p.locator(".ex-page")
  await expect(board.locator(".ex-grid")).toContainText(job.number)
  await board.locator("th").filter({ hasText: "毛重" }).locator("button").click()
  await expect(board.getByRole("columnheader", { name: /毛重/ })).toHaveAttribute(
    "aria-sort",
    "ascending",
  )
  const first = await board.locator(".ex-grid tbody tr").first().getByRole("link").first().innerText()
  const change = await query(p, "选中第1行，高亮第1行")
  expect(change.interaction.view.sort).toEqual(["weight"])
  await expect(board.locator(".ex-grid .ex-selected.ex-flagged")).toContainText(first)
  await fit(p)
})
