// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { button, currentRecord, dialog, fit, fixtureProvider, link, test, unique } from "./support"
import { ask } from "./rfqSteps"

const comparison = "客户询价中“待询运价”，“待核对”是什么意思？"

async function capture(p: Page, key: string) {
  await fit(p)
  if (process.env.PORTFOLD_ACCEPTANCE_IMAGES === "1")
    await p.screenshot({
      path: "../.local/guidance/" + key + ".png",
      animations: "disabled",
    })
}

test("Business definitions stay available without a provider on desktop and phone", async ({
  page: p,
  add,
}) => {
  await add("team", { action: "ai", active: false })
  const mail = await add("inbox", {
    subject: "空运出口 CNPVG → DEFRA " + unique(),
    body: "普货，纸箱包装，120 kg，请核实运价和班期。",
  })
  await p.goto("/rfqs")
  await button(p, "打开助手").click()
  const panel = dialog(p)
  const response = await ask(p, comparison)
  expect(response.mode).toBe("local")
  expect(response.model_call).toBeUndefined()
  expect(response.proof.rfq).toBeUndefined()
  const definitions = panel.getByRole("region", { name: "业务说明" })
  await expect(definitions.getByRole("article")).toHaveCount(2)
  await expect(definitions).toContainText("待供应商回价")
  await expect(definitions).toContainText("尚未关联客户")
  await capture(p, "desktop-glossary")
  const byStage = await ask(p, "这两种状态分别有几份？")
  expect(byStage.proof.rfq.breakdown.review).toBeGreaterThanOrEqual(1)
  expect(byStage.proof.rows).toHaveLength(2)
  for (const row of byStage.proof.rows) {
    expect((await currentRecord(p, row.to)).count).toBe(Number(row.value))
    await expect(
      panel
        .locator(".answer")
        .last()
        .locator('a[href="' + row.to + '"]'),
    ).toBeVisible()
  }
  await capture(p, "enquiries-by-stage")
  await link(definitions, "查看待核对").click()
  await expect(p.getByLabel("询价阶段", { exact: true })).toHaveValue("review")
  await expect(panel).toBeVisible()
  await expect(panel).toHaveAttribute("aria-modal", "false")
  const more = await ask(p, "那待报价呢？")
  expect(more.proof.definitions[0].key).toBe("rfq.price")
  await p.setViewportSize({ width: 375, height: 812 })
  await button(panel, "全屏办理").click()
  await button(panel, "新对话").click()
  const compareAgain = await ask(p, comparison)
  expect(compareAgain.agent.tool).toBe("explain_business")
  await expect(definitions.getByRole("article")).toHaveCount(2)
  await capture(p, "phone-glossary")
  await link(definitions, "查看待询运价").click()
  await expect(panel).not.toBeVisible()
  await expect(p.getByLabel("询价阶段", { exact: true })).toHaveValue("source")
  await p.goto("/rfqs/" + mail.id)
  await p.getByText("为什么是这个阶段？", { exact: true }).click()
  await expect(p.locator(".rq-stage-help")).toContainText(response.proof.definitions[1].meaning)
  await capture(p, "phone-stage")
  await button(p, "打开助手").click()
  const current = await ask(p, "为什么这份询价处于待核对？")
  expect(current.proof.rfq.id).toBe(mail.id)
  expect(current.answer).toContain("尚未完成人工核对")
  expect(current.interaction).toBeUndefined()
  const live = await currentRecord(p, "/rfqs/" + mail.id)
  expect(live.owner).toBeNull()
  expect(live.version).toBe(mail.version)
  if (await button(panel, "全屏办理").count()) await button(panel, "全屏办理").click()
  const index = await ask(p, "询价中的状态有哪些？")
  expect(index.agent.tool).toBe("explain_business")
  expect(index.proof.rfq).toBeUndefined()
  await expect(panel.locator(".answer").last()).toContainText("17 个阶段")
  await expect(panel.locator(".answer").last()).toContainText("补件待核对")
  await capture(p, "phone-overview")
  const all = await ask(p, "这些阶段各有多少份？")
  const desk = await currentRecord(p, "/rfqs")
  expect(all.proof.rows).toHaveLength(17)
  expect(all.proof.rfq.total).toEqual(desk.count)
  for (const [key, number] of Object.entries(all.proof.rfq.breakdown))
    expect(number).toBe(desk.stages[key] ?? 0)
  await fit(p)
})

test("A verified interpretation shows separate desk totals and personal priorities", async ({
  page: p,
  add,
}) => {
  await add("team", { action: "ai", active: true, provider: fixtureProvider })
  try {
    const mail = await add("inbox", {
      subject: "海运进口 NLRTM → CNSHA " + unique(),
      body: "海运进口 1 x 20GP 普货，请报运价。",
    })
    const file = await currentRecord(p, "/rfqs/" + mail.id)
    await add(
      "rfqs/" + mail.id + "/assign",
      { owner: file.me, basis: file.basis, evidence: "当班认领" },
      file.version,
    )
    await p.goto("/rfqs")
    await button(p, "打开助手").click()
    const panel = dialog(p)
    await panel.getByRole("button", { name: /切到 AI/ }).click()
    const answer = await ask(p, comparison)
    expect(answer.mode).toBe(fixtureProvider)
    expect(answer.model_calls).toHaveLength(1)
    expect(answer.agent.tool).toBe("explain_business")
    await expect(panel.locator(".pf-model-origin").last()).toContainText("系统提供定义")
    await capture(p, "provider-glossary")
    const prompt = "待核对是什么意思？目前有多少这样的询价？哪些需要我今天优先处理？"
    const result = await ask(p, prompt)
    const { total, priority } = result.proof.rfq
    expect(total).toBeGreaterThanOrEqual(1)
    // The promised response may be after midnight in the office. Compare both
    // links against the signed-in desk instead of assuming it is due today.
    expect((await currentRecord(p, priority.to)).count).toBe(priority.total)
    expect((await currentRecord(p, result.proof.to)).count).toBe(total)
    expect(priority.total).toBeLessThanOrEqual(total)
    expect(result.interaction).toBeUndefined()
    const latest = panel.locator(".answer").last()
    await expect(latest).toContainText("当前业务")
    await expect(latest.getByRole("link", { name: /查看本人待跟进/ })).toHaveAttribute(
      "href",
      priority.to,
    )
    await expect(latest.getByRole("link", { name: "查看全部匹配询价" })).toHaveAttribute(
      "href",
      result.proof.to,
    )
    await capture(p, "mixed-priorities")
    await latest.getByRole("link", { name: /查看本人待跟进/ }).click()
    await expect(p).toHaveURL(new RegExp("/rfqs[?]"))
    await expect(panel).toBeVisible()
    await expect(p.getByLabel("询价阶段", { exact: true })).toHaveValue("review")
    const current = await currentRecord(p, "/rfqs/" + mail.id)
    expect(current.owner).toBe(file.me)
    const inferred = await ask(p, "我想了解航空舱位申请的操作方法")
    expect(inferred.agent.tool).toBe("explain_business")
    expect(inferred.proof.definitions[0].key).toBe("air.request")
    expect(inferred.proof.rfq).toBeUndefined()
    await expect(panel.locator(".answer").last()).toContainText("模型根据你的描述匹配")
    await expect(panel.locator(".answer").last()).toContainText("航司确认")
    await capture(p, "inferred-term")
  } finally {
    await add("team", { action: "ai", active: false })
  }
})

test("A mismatched tool leaves an explanation and a content-free receipt", async ({ page: p, add }) => {
  await add("team", { action: "ai", active: true, provider: fixtureProvider })
  try {
    await p.setViewportSize({ width: 390, height: 844 })
    await p.goto("/bills")
    await button(p, "打开助手").click()
    const panel = dialog(p)
    await button(panel, "全屏办理").click()
    await panel.getByRole("button", { name: /切到 AI/ }).click()
    const text = "账单复核是什么意思？"
    const answer = await ask(p, text)
    expect(answer.degraded).toBe(true)
    expect(answer.model_call.diagnostic).toBe("tool")
    expect(answer.model_calls).toHaveLength(1)
    await expect(panel).toContainText("工具不适用于本次问题")
    await expect(panel).toContainText("制单人以外")
    await capture(p, "declined-tool")
    await link(panel, "回执 AI-" + answer.model_call.id).click()
    await expect(p).toHaveURL(new RegExp("/audit/" + answer.model_call.id + "$"))
    await expect(panel).not.toBeVisible()
    await expect(p.locator(".pf-receipt-issue")).toBeInViewport()
    await expect(p.locator(".pf-receipt-issue")).toContainText("核对工具和范围")
    await expect(p.locator(".pf-receipt-issue")).toContainText("工具不适用于本次问题")
    await expect(p.locator(".raw-text").first()).not.toContainText(text)
    await capture(p, "model-receipt")
  } finally {
    await add("team", { action: "ai", active: false })
  }
})
