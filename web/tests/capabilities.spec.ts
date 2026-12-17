// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { writeFileSync } from "node:fs"
import { join } from "node:path"
import { ask } from "./rfqSteps"
import { button, currentRecord, dialog, fit, fixtureProvider, test, unique } from "./support"

const both = "比选有效运价如何在系统中操作？\n向供应商询价在系统中如何操作？"
async function proof(p: Page, tag: string, observed?: { answer: string; agent: { goals: unknown[] } }) {
  await fit(p)
  await expect
    .poll(() => dialog(p).evaluate((d) => d.scrollWidth - d.clientWidth))
    .toBeLessThanOrEqual(1)
  const output = process.env.PORTFOLD_AGENT_UI_EVIDENCE
  if (output || process.env.PORTFOLD_ACCEPTANCE_IMAGES === "1") {
    await p.screenshot({
      path: join(output || "../.local/capability-ui", tag + ".png"),
      animations: "disabled",
    })
    if (output && observed) {
      const {
        answer,
        agent: { goals },
      } = observed
      const clipboard = dialog(p)
        .locator(".answer")
        .last()
        .locator(":scope > .section-header")
        .getByRole("button", { name: "复制", exact: true })
      await expect(clipboard).toBeVisible()
      await p
        .context()
        .grantPermissions(["clipboard-read", "clipboard-write"], { origin: new URL(p.url()).origin })
      await clipboard.click()
      await expect(
        dialog(p)
          .locator(".answer")
          .last()
          .locator(":scope > .section-header")
          .getByRole("button", { name: "已复制", exact: true }),
      ).toBeVisible()
      expect(
        await p.evaluate(
          async (expected) => (await navigator.clipboard.readText()) === expected,
          answer,
        ),
      ).toBe(true)
      writeFileSync(join(output, tag + ".json"), JSON.stringify({ answer, goals }))
    }
  }
}

test("two distinct procedures lead to the matched tariff form and supplier section", async ({
  page: p,
  add,
}) => {
  const key = unique(),
    name = "Cloud " + key,
    email = key + "@example.org"
  const client = await add("customers", { name, email })
  const mail = await add("inbox", {
    sender: email,
    subject: "空运出口 PVG - FRA " + key,
    body: "普货 1 x LOOSE\n品名：展示样品\n毛重：100 kg",
  })
  const data = await currentRecord(p, "/inbox/" + mail.id)
  await add("inbox/" + mail.id + "/review", { customer: client.id, fields: data.fields }, mail.version)
  await add("team", { action: "ai", active: true, provider: fixtureProvider })
  try {
    const path = "/rfqs/" + mail.id
    const start = await currentRecord(p, path)
    await p.goto("/rfqs")
    await button(p, "打开助手").click()
    const panel = dialog(p),
      answer = panel.locator(".answer").last()
    await panel.getByRole("button", { name: /切到 AI/ }).click()
    const initial = await ask(p, both)
    expect(initial.agent.version).toBe(2)
    expect(initial.agent.pending).toBe(0)
    expect(initial.interaction).toBeUndefined()
    expect(initial.model_calls).toHaveLength(1)
    const cards = answer.locator(".pf-goal")
    await expect(cards).toHaveCount(2)
    await expect(cards.first()).toContainText("核对路线和计费方式")
    await expect(cards.first()).toContainText("可用运价")
    await expect(cards.last()).toContainText("复制草稿")
    await expect(cards.last().locator(".pf-explanation")).toContainText("不外发也不登记")
    await expect(cards.last()).toContainText("登记只记录已发生的联系，不会发信")
    expect(initial.answer).not.toContain("拟造凭证")
    await expect(answer).not.toContainText("拟造凭证")
    await proof(p, "dual-desk", initial)
    await cards
      .first()
      .getByRole("link", { name: /选择记录/ })
      .click()
    await expect(p.locator(".rq-focus")).toContainText("对客报价")
    await p.locator(".rq-row").filter({ hasText: mail.number }).click()
    await expect(p).toHaveURL(new RegExp(path + "#customer-offers$"))
    await expect(p.locator("#customer-offers")).toBeInViewport()
    await button(p, "创建报价").click()
    await expect(dialog(p).locator("form")).toBeVisible()
    await p.keyboard.press("Escape")
    await expect(panel.locator(".pf-goals").last()).toBeVisible()
    // Save the first detail. The next link temporarily visits a list before
    // returning to this very same record.
    await expect(panel.locator(".pf-head small")).toContainText("比选有效运价如何")
    await cards
      .last()
      .getByRole("link", { name: /选择记录/ })
      .click()
    await expect(p.locator(".rq-focus")).toContainText("采购询价与比选")
    await p.locator(".rq-row").filter({ hasText: mail.number }).click()
    await expect(p).toHaveURL(new RegExp(path + "#suppliers$"))
    await expect(p.locator("#suppliers")).toBeInViewport()
    await expect(button(p, "登记供应商询价")).toBeEnabled()
    await p.locator("#suppliers summary").filter({ hasText: "供应商询价草稿" }).click()
    await expect(button(p, "复制草稿")).toBeEnabled()
    await proof(p, "dual-target")
    await expect(panel.locator(".pf-head small")).toContainText("比选有效运价如何")
    await p.setViewportSize({ width: 375, height: 812 })
    await p.goto("/")
    await button(p, "打开助手").click()
    await button(panel, "全屏办理").click()
    await button(panel, "记录").click()
    await panel.getByLabel("搜索对话").fill("比选有效运价如何")
    await panel.locator(".pf-history .pf-row").first().click()
    await expect(cards).toHaveCount(2)
    await expect(p).toHaveURL(new RegExp(path + "$"))
    await expect(panel.locator(".context-line")).toContainText("已选 1 条")
    const restored = [
      ["rfq.rates", "比选有效运价", "customer-offers", "可用运价"],
      ["rfq.supplier", "向供应商询价", "suppliers", "供应商询价草稿"],
    ] as const
    for (const [index, [key, title, focus, step]] of restored.entries()) {
      const card = cards.nth(index)
      await expect(card).toHaveAccessibleName(title)
      await expect(card.locator(".pf-goal-head span")).toHaveText("0" + (index + 1))
      await expect(card).toHaveAttribute("data-status", "grounded")
      const entry = card.locator(".pf-grounding")
      await expect(entry).toHaveAttribute("data-capability", key)
      await expect(entry).toContainText(step)
      const link = entry.getByRole("link", { name: "选择记录 · " + title, exact: true })
      await expect(link).toHaveAttribute("href", "/rfqs?focus=" + focus)
      await card.scrollIntoViewIfNeeded()
      await expect(entry).toBeInViewport({ ratio: 0.95 })
      await expect(link).toBeInViewport({ ratio: 0.95 })
      await proof(p, "dual-reopened-" + focus)
    }
    await expect(answer).not.toContainText("拟造凭证")
    await expect(cards.last()).toContainText("不外发也不登记")
    await button(panel, "问答上下文").click()
    const consent = panel.getByRole("checkbox", { name: "允许模型回查工具依据" })
    await expect(consent).not.toBeChecked()
    await consent.check()
    await button(panel, "完成设置").click()
    const draft = await ask(p, "替我准备后者的草稿，先不要联系。")
    expect(draft.work.uid).toBe(initial.work.uid)
    expect(draft.agent.pending).toBe(0)
    expect(draft.agent.goals).toMatchObject([
      {
        kind: "prepare",
        status: "grounded",
        reviewed: true,
        cards: [
          { key: "rfq.supplier", record: mail.number, version: start.version, to: path + "#suppliers" },
        ],
      },
    ])
    expect(draft.interaction).toBeUndefined()
    expect(draft.model_calls.map((x: { status: string }) => x.status)).toEqual(["returned", "returned"])
    expect(draft.model_calls.map((x: { scope: string }) => x.scope)).toEqual(["context", "tool_results"])
    await expect(answer.locator(".pf-document")).toContainText("CNPVG")
    await expect(answer.locator(".pf-document")).not.toContainText(name)
    await proof(p, "dual-phone", draft)
    await button(panel, "继续编辑草稿").click()
    const note = panel.getByLabel("工作笔记")
    await expect(note).toHaveValue(/DEFRA/)
    const revised = "请复核舱位\n" + (await note.inputValue())
    await note.fill(revised)
    await button(panel, "对话").click()
    await button(panel, "关闭").click()
    await expect(panel).toBeHidden()
    await p.setViewportSize({ width: 1440, height: 960 })
    await p.reload()
    await button(p, "打开助手").click()
    await button(panel, "记录").click()
    await panel.getByLabel("搜索对话").fill("比选有效运价如何")
    await panel.locator(".pf-history .pf-row").first().click()
    await button(panel, "办理").click()
    await expect(panel.getByLabel("工作笔记")).toHaveValue(revised)
    await proof(p, "dual-restored")
    const end = await currentRecord(p, path)
    expect(end.version).toBe(start.version)
    expect(end.basis).toBe(start.basis)
    expect(end.bids).toEqual([])
    expect(end.offers).toEqual([])
  } finally {
    await add("team", { action: "ai", active: false })
  }
})

test("an unavailable control and a missing goal remain explicit on a narrow screen", async ({
  page: p,
  add,
}) => {
  const mail = await add("inbox", { subject: "空运出口 " + unique(), body: "请核实到港时间" })
  await add("team", { action: "ai", active: true, provider: fixtureProvider })
  try {
    await p.setViewportSize({ width: 320, height: 760 })
    await p.goto("/rfqs/" + mail.id)
    await button(p, "打开助手").click()
    const panel = dialog(p),
      latest = panel.locator(".answer").last()
    await button(panel, "全屏办理").click()
    await panel.getByRole("button", { name: /切到 AI/ }).click()
    await ask(p, both)
    const second = await ask(p, "第二个为什么看不到？")
    expect(second.agent.goals).toHaveLength(1)
    expect(second.agent.goals[0]).toMatchObject({
      status: "blocked",
      kind: "inspect",
      cards: [
        {
          key: "rfq.supplier",
          record: mail.number,
          version: mail.version,
          issue: "请先核对有效客户。",
          to: "/inbox/" + mail.id,
        },
      ],
    })
    const blocked = latest.getByRole("article", { name: "向供应商询价" })
    await expect(blocked).toHaveAttribute("data-status", "blocked")
    const supplier = blocked.locator('[data-capability="rfq.supplier"]')
    await expect(supplier).toContainText("请先核对有效客户")
    await expect(supplier).toContainText(mail.number + " · v" + mail.version)
    await expect(supplier.getByRole("link", { name: "核实前提 · 向供应商询价" })).toHaveAttribute(
      "href",
      "/inbox/" + mail.id,
    )
    await supplier.scrollIntoViewIfNeeded()
    await proof(p, "blocked", second)
    const incomplete = await ask(p, "我想先核对已有合同价。找船东拿价呢？")
    expect(incomplete.agent.pending).toBe(1)
    await expect(latest.locator(".pf-goal")).toHaveCount(2)
    expect(incomplete.agent.goals).toMatchObject([
      { status: "blocked", cards: [{ key: "rfq.rates", record: mail.number }] },
      { status: "pending", reason: "uncovered", subject: "找船东拿价呢？", cards: [] },
    ])
    await expect(latest.locator(".pf-pending")).toContainText("待核实 · 1")
    const first = latest.locator(".pf-goal").nth(0)
    await expect(first).toHaveAttribute("data-status", "blocked")
    await expect(first.locator('[data-capability="rfq.rates"]')).toContainText("可用运价")
    const gap = latest.locator(".pf-goal").nth(1)
    await expect(gap).toHaveAttribute("data-status", "pending")
    await expect(gap.locator(".pf-goal-head")).toContainText("找船东拿价呢？")
    await expect(gap.locator(".pf-goal-note")).toContainText("这部分要求没有对应的回答")
    await expect(gap.getByRole("link")).toHaveCount(0)
    await gap.scrollIntoViewIfNeeded()
    await expect(gap).toBeInViewport({ ratio: 0.98 })
    await proof(p, "gap", incomplete)
    const after = await currentRecord(p, "/rfqs/" + mail.id)
    expect(after.version).toBe(mail.version)
    expect(after.bids).toEqual([])
    expect(after.offers).toEqual([])
  } finally {
    await add("team", { action: "ai", active: false })
  }
})

test("an unanswered stage inspection resolves a real owner and the related link focuses on every click", async ({
  page: p,
  add,
}) => {
  const key = unique(),
    email = key + "@example.org"
  const client = await add("customers", { name: "Cloud " + key, email })
  for (const label of ["other 1", "other 2"])
    await add("inbox", { sender: email, subject: label + " " + key, body: "PVG to FRA" })
  const mail = await add("inbox", {
    sender: email,
    subject: "空运出口 PVG - FRA " + key,
    body: "普货 1 x LOOSE\n品名：展示样品\n毛重：100 kg",
  })
  const raw = await currentRecord(p, "/inbox/" + mail.id)
  await add("inbox/" + mail.id + "/review", { customer: client.id, fields: raw.fields }, mail.version)
  await add("team", { action: "ai", active: true, provider: fixtureProvider })
  try {
    const path = "/rfqs/" + mail.id
    const start = await currentRecord(p, path)
    expect(start.stage).toBe("source")
    expect(start.responsibility.capacity).toBe("dispatch")
    await p.goto("/rfqs?scope=open&q=" + key)
    await expect(p.locator(".rq-row").filter({ hasText: mail.number })).toBeVisible()
    await button(p, "打开助手").click()
    const chat = dialog(p),
      answer = chat.locator(".answer").last()
    await chat.getByRole("button", { name: /切到 AI/ }).click()
    const question = "这里的待询运价，需要怎么继续处理？是谁需要负责处理？"
    const result = await ask(p, question)
    expect(result.agent.pending).toBe(0)
    expect(result.proof.ownership).toMatchObject({ stage: "source", count: 1, visible: 3 })
    const goals = answer.locator(".pf-goal")
    await expect(goals).toHaveCount(2)
    await expect(goals.last()).toContainText(start.responsibility.name)
    await expect(goals.last()).toContainText("负责分派")
    await expect(goals.last()).toContainText(mail.number)
    const follow = goals.first().locator('[data-capability="rfq.supplier"] a')
    await expect(follow).toHaveAttribute("href", "/rfqs?scope=open&q=" + key + "&focus=suppliers")
    for (let n = 0; n < 2; n++) {
      await follow.click()
      await expect(p.locator(".rq-focus")).toContainText("采购询价与比选")
      await expect(p.locator(".rq-focus")).toBeFocused()
    }
    await p.locator(".rq-row").filter({ hasText: mail.number }).click()
    await expect(p.locator("#suppliers")).toBeInViewport()
    const selected = await ask(p, question)
    expect(selected.agent.pending).toBe(0)
    await expect(follow).toHaveAttribute("href", path + "#suppliers")
    for (let n = 0; n < 2; n++) {
      await p.locator(".rq-detail h1").scrollIntoViewIfNeeded()
      await follow.click()
      await expect(p.locator("#suppliers")).toBeInViewport()
      await expect(p.locator("#suppliers")).toBeFocused()
      await expect(button(p, "登记供应商询价")).toBeEnabled()
    }
    await expect(answer).not.toContainText("只有概念说明")
    await proof(p, "stage-responsibility")
    const end = await currentRecord(p, path)
    expect(end.responsibility).toEqual(start.responsibility)
    expect(end.version).toBe(start.version)
  } finally {
    await add("team", { action: "ai", active: false })
  }
})
