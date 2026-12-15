// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page, type Browser } from "@playwright/test"
import {
  test,
  button,
  dialog,
  fit,
  unique,
  colleague,
  peerAccess,
  fixtureProvider,
  type Add,
} from "./support"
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
export async function scene(browser: Browser, add: Add, payable = "970") {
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
            amount: expense ? payable : "1030",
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

test("Pin a private view, compare live rows to its snapshot, then publish and withdraw access", async ({
  page: p,
  browser,
  add,
}) => {
  const name = "航线复盘 " + unique()
  const customer = await add("customers", { name })
  const make = () =>
    add("shipments", {
      customer: customer.id,
      origin: "CNSHA",
      destination: "USLGB",
      equipment: "40HQ",
      quantity: 1,
      weight: "234.12",
      reference: unique(),
    })
  const first = await make()
  await p.goto("/explore")
  const board = p.locator(".ex-page")
  await button(board, "筛选").click()
  const form = board.locator(".ex-controls .ex-form")
  await form.getByRole("combobox", { name: "字段", exact: true }).selectOption("customer_name")
  await form.getByLabel("条件值").fill(name)
  await button(board, "应用条件").click()
  await button(board, "收起配置").click()
  await expect(board.locator(".ex-grid")).toContainText(first.number)
  await button(board, "保存视图").click()
  const shelf = board.locator(".ex-shelf")
  await shelf.getByLabel("视图名称").fill(name)
  await shelf.getByLabel("保留当时结果").check()
  await shelf.getByLabel("加入工作台").check()
  await button(shelf, "确认保存").click()
  await expect(p).toHaveURL(/explore\?saved=/)
  const link = p.url()
  await expect(board.locator(".ex-library")).toContainText("仅本人")
  const peer = await colleague(browser, add, "ops")
  try {
    await peer.goto(link)
    await expect(button(peer, "打开标准视图")).toBeVisible()
    await p.goto("/")
    await p.getByRole("region", { name: "固定视图" }).getByRole("link", { name }).click()
    await expect(board.locator(".ex-grid")).toContainText(first.number)
    const next = await make()
    await button(board, "刷新").click()
    await expect(board.locator(".ex-grid")).toContainText(next.number)
    await board.getByLabel("对照快照").selectOption("1")
    await expect(board.locator(".ex-frozen")).toContainText("新进入 1")
    await expect(board.locator(".ex-grid")).toContainText(first.number)
    await expect(board.locator(".ex-grid")).not.toContainText(next.number)
    await capture(p, "saved-comparison")
    await button(board, "切回实时").click()
    await expect(board.locator(".ex-grid")).toContainText(next.number)
    await button(board, "更新与分享").click()
    await shelf.getByLabel("可见范围").selectOption("office")
    await button(shelf, "确认保存并共享").click()
    await expect(board.locator(".ex-library")).toContainText("V2")
    await peer.reload()
    await expect(peer.locator(".ex-grid")).toContainText(next.number)
    await expect(peer.getByLabel("对照快照")).toHaveCount(0)
    await button(board, "归档视图").click()
    await button(shelf, "确认归档").click()
    await expect(p).toHaveURL(/\/explore$/)
    await peer.reload()
    await expect(button(peer, "打开标准视图")).toBeVisible()
  } finally {
    await peer.close()
  }
})

test("A lead publishes a definition and reuses its exact revision in chat, work and reports", async ({
  page: p,
  add,
  browser,
}) => {
  const name = "低质量业务" + unique()
  const job = await scene(browser, add, "990")
  const other = await scene(browser, add)
  await p.setViewportSize({ width: 1480, height: 980 })
  await p.goto("/shipments")
  await button(p, "打开助手").click()
  const result = await query(p, "查询毛利率低于 3% 且客户账期超过 60 天的业务")
  expect(result.interaction.result.counts.matched).toBeGreaterThan(0)
  await button(dialog(p), "收起助手").click()
  const board = p.locator(".ex-page"),
    box = board.locator(".ex-terms")
  await expect(board.locator(".ex-grid")).toContainText(job.number)
  await expect(board.locator(".ex-grid")).not.toContainText(other.number)
  await button(box, "发布为企业口径").click()
  await box.getByLabel("口径名称").fill(name)
  await box.getByLabel("业务含义").fill("实际毛利率低于 3% 且客户账期超过 60 天")
  await box.getByLabel("变更原因").fill("对账后逐票复核")
  await button(box, "预览口径").click()
  await expect(box.locator(".ex-confirm")).toContainText(name + " · v1")
  await expect(box.locator(".ex-fixed")).toContainText("毛利率")
  await fit(p)
  await capture(p, "term-preview")
  await button(box, "确认发布").click()
  await expect(box.locator(".ex-line").first()).toContainText(name)
  await button(box, "移除口径").click()
  await expect(board.locator(".ex-grid")).toContainText(other.number)
  await button(p, "打开助手").click()
  const again = await query(p, "查询" + name)
  expect(again.interaction.result.basis.concept.version).toEqual(1)
  await expect(dialog(p)).toContainText(name + " · v1")
  await button(dialog(p), "收起助手").click()
  await expect(board.locator(".ex-grid")).toContainText(job.number)
  await p.setViewportSize({ width: 375, height: 800 })
  await board
    .locator(".ex-cards")
    .getByLabel("选中 " + job.number)
    .check()
  await button(box, "交办复核 · " + job.number).click()
  await box.getByLabel("交办说明").fill("请与客户经理核实结算安排")
  await button(box, "预览任务").click()
  await expect(box.locator(".ex-confirm")).toContainText("结算安排")
  await fit(p)
  await capture(p, "term-task")
  await button(box, "确认交办").click()
  await expect(box.locator(".ex-confirm")).toHaveCount(0)
  await box.getByRole("link", { name: "按此口径分析" }).click()
  const report = p.locator(".mt-definition")
  await expect(report).toContainText("实际毛利率低于 3%")
  await expect(p.locator(".mt-records")).toContainText(job.number)
  await expect(p.locator(".mt-records")).not.toContainText(other.number)
  await fit(p)
  await p.setViewportSize({ width: 1480, height: 980 })
  await button(report, "核对企业口径").click()
  await button(box, "企业口径").click()
  await box.getByLabel("查找企业口径").fill(name)
  await button(box, "修订口径").click()
  await board
    .locator(".ex-panel > .ex-chips")
    .getByRole("button", { name: /^实际毛利率/ })
    .click()
  await board.locator(".ex-edit input").fill("5")
  await button(board, "更新条件").click()
  await expect(board.locator(".ex-grid")).toContainText(other.number)
  await box.getByLabel("业务含义").fill("毛利率低于 5% 且账期超过 60 天")
  await box.getByLabel("变更原因").fill("扩大复核范围")
  await button(box, "预览口径").click()
  await expect(box.locator(".ex-confirm")).toContainText(name + " · v2")
  await button(box, "确认发布").click()
  await expect(box.locator(".ex-line").first()).toContainText(name + " · v2")
  await button(box, "企业口径").click()
  await button(box, "版本记录").click()
  await box.getByRole("button", { name: /^v1 ·/ }).click()
  await expect(box.locator(".ex-versions")).toContainText("对账后逐票复核")
  await fit(p)
  await capture(p, "term-history")
  await button(box, "返回口径列表").click()
  await button(box, "停用").click()
  await box.getByLabel("变更原因").fill("本轮复核已结束")
  await button(box, "预览口径").click()
  await button(box, "确认停用").click()
  await expect(box).not.toContainText(name)
})

test("Combine weight and missing delivery proof then refine a manual edit in the same chart", async ({
  page: p,
  add,
}) => {
  const name = "青澜电子 " + unique()
  const customer = await add("customers", { name })
  async function air(weight: string, destination: string) {
    return add("shipments", {
      customer: customer.id,
      mode: "air",
      direction: "export",
      origin: "CNPVG",
      destination,
      equipment: "LOOSE",
      quantity: 1,
      weight,
      reference: unique(),
    })
  }
  const lax = await air("425.85", "USLAX")
  await air("370.5", "USJFK")
  await air("300", "USLAX")
  const signed = await air("650", "USLAX")
  await add("documents", { kind: "pod", shipment: signed.id, text: "Delivered to receiving desk" })
  await p.setViewportSize({ width: 1512, height: 948 })
  await p.goto("/shipments")
  await button(p, "打开助手").click()
  const response = await query(
    p,
    "找出空运出口单票，客户为“" +
      name +
      "”，毛重超过 300 公斤且缺少签收单，按目的地分组，汇总毛重，用柱状图展示",
  )
  expect(response.interaction.result.counts.matched).toBe(2)
  await expect(p).toHaveURL(/\/explore$/)
  const board = p.locator(".ex-page")
  await expect(board.locator(".ex-points")).toContainText("USJFK")
  await expect(board.locator(".ex-total")).toContainText("796.35")
  await expect(dialog(p)).toContainText("796.35 kg")
  await fit(p)
  await expect(board.locator(".ex-chips")).toContainText("毛重 大于 300 kg")
  await expect(board.locator(".ex-chips")).toContainText("缺少未归档的签收证明")
  await capture(p, "composite")
  await board.locator(".ex-chips").getByRole("button", { name: /^毛重/ }).click()
  await board.locator(".ex-edit input").fill("290")
  await button(board, "更新条件").click()
  await expect(board.locator(".ex-total")).toContainText("1,096.35")
  const next = await query(p, "再加条件，目的地等于 USLAX")
  expect(next.interaction.result.counts.matched).toBe(2)
  expect(next.interaction.view.layout).toEqual("chart")
  expect(next.interaction.view.definition.where.all).toContainEqual({
    field: "weight",
    op: "gt",
    value: "290",
  })
  await expect(board.locator(".ex-total")).toContainText("725.85")
  await expect(board.locator(".ex-points")).not.toContainText("USJFK")
  await expect(dialog(p).locator(".answer").last()).toContainText(lax.number)
  await expect(dialog(p).locator(".answer").last()).not.toContainText(signed.number)
  await p.setViewportSize({ width: 390, height: 844 })
  await expect(dialog(p).locator(".answer .prose").last()).toBeInViewport()
  await button(dialog(p), "关闭").click()
  await expect(board.locator(".ex-total")).toContainText("725.85")
  await fit(p)
  await capture(p, "composite-phone")
})

test("Confirm an authorized model field suggestion by editing the question before any query", async ({
  page: p,
  add,
}) => {
  const name = "澜湾 " + unique()
  const customer = await add("customers", { name })
  const job = await add("shipments", {
    customer: customer.id,
    mode: "air",
    direction: "export",
    origin: "CNPVG",
    destination: "USLAX",
    equipment: "LOOSE",
    quantity: 1,
    weight: "315.5",
    reference: unique(),
  })
  const text = "查询空运出口单票，含包装的重量超过 327.85 kg，客户为“" + name + "”，按目的地分组"
  await add("team", { action: "ai", active: true, provider: fixtureProvider })
  try {
    await p.goto("/shipments")
    await button(p, "打开助手").click()
    const chat = dialog(p)
    await chat.getByRole("button", { name: /切到 AI/ }).click()
    const before = await query(p, text)
    expect(before.suggestion).toEqual({
      phrase: "含包装的重量",
      title: "毛重",
      question: text.replace("含包装的重量", "毛重"),
    })
    expect(before.interaction).toBeUndefined()
    await expect(chat).toContainText("本次尚未查询")
    await expect(p).toHaveURL(/\/shipments$/)
    await button(chat, "用建议字段编辑问题").click()
    const input = chat.getByLabel("业务问题")
    await expect(input).toHaveValue(before.suggestion.question)
    await expect(input).toBeFocused()
    await expect(p).toHaveURL(/\/shipments$/)
    await capture(p, "field-suggestion")
    const after = await query(p, before.suggestion.question.replace("327.85", "310"))
    expect(after.mode).toBe("local")
    expect(after.interaction.result.counts.matched).toBe(1)
    await expect(p).toHaveURL(/\/explore$/)
    await expect(p.locator(".ex-grid")).toContainText(job.number)
    await fit(p)
  } finally {
    await add("team", { action: "ai", active: false })
  }
})
