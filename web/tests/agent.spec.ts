// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { day } from "../src/labels"
import type { Member } from "../src/types"
import { button, currentRecord, dialog, fit, fixtureProvider, test, unique } from "./support"

const plan = "未来三天我有哪些事情需要处理？帮我安排一下优先级。"
async function ask(page: Page, question: string) {
  const chat = dialog(page)
  await chat.getByLabel("业务问题").fill(question)
  const waiting = page.waitForResponse(
    (r) => r.url().endsWith("/api/assist/") && r.request().method() === "POST",
  )
  await button(chat, "提问").click()
  const response = await waiting
  expect(response.ok()).toBeTruthy()
  await expect(chat.locator(".exchange").last().locator(".answer")).toBeVisible()
  return response.json()
}

async function verify(page: Page, name: string) {
  await fit(page)
  await expect
    .poll(() =>
      dialog(page)
        .locator(".chatlog, .pf-context-details, .pf-schedule")
        .evaluateAll((nodes) => nodes.every((node) => node.scrollWidth <= node.clientWidth + 1)),
    )
    .toBe(true)
  if (process.env.PORTFOLD_ACCEPTANCE_IMAGES === "1") {
    await page.screenshot({ path: "../.local/agent-" + name + ".png", animations: "disabled" })
  }
}

test("an office clock, optional workload review and a private absence plan survive a mobile resume", async ({
  page: p,
  add,
}) => {
  await add("team", { action: "ai", active: true, provider: fixtureProvider })
  try {
    const people: Member[] = await currentRecord(p, "/team")
    const me = people.find((m) => m.username === "lin.test")!
    const token = unique()
    const assignment = await add("tasks", {
      title: "核对出口提单 " + token,
      owner: me.id,
      due_on: day(2),
    })
    await add("tasks", { title: "追踪舱位 " + token, owner: me.id, due_on: day(1) })
    await add("tasks", { title: "区间外 " + token, owner: me.id, due_on: day(4) })
    await p.goto("/tasks")
    await button(p, "打开助手").click()
    const chat = dialog(p)
    const current = chat.locator(".answer").last()
    await chat.getByRole("button", { name: /切到 AI/ }).click()
    const clock = await ask(p, "今天几月几号？")
    expect(clock.agent.today).toBe(day())
    expect(clock.mode).toBe(fixtureProvider)
    expect(clock.agent.tool).toBe("get_business_calendar")
    await expect(current).toContainText(clock.agent.weekday)
    await current.locator(".pf-tool-trace summary").click()
    await expect(current).toContainText(fixtureProvider === "bigmodel" ? "21 tokens" : "用量未知")
    await expect(current).toContainText("机构日历")
    await verify(p, "date")
    const self = await ask(p, "我是谁？")
    expect(self.answer).toContain(me.name)
    await button(chat, "新对话").click()
    await button(chat, "问答上下文").click()
    const profile = chat.getByRole("region", { name: "本轮上下文" })
    await expect(profile).toContainText(me.name)
    await expect(profile).toContainText(day())
    const tools = profile.locator(".pf-context-tools")
    await tools.locator("summary").click()
    await expect(tools).toContainText("机构日历")
    await expect(tools).toContainText("交接只能准备草稿")
    await expect(profile.locator(".pf-context-plan")).toHaveCount(0)
    await verify(p, "tools")
    await tools.locator("summary").click()
    const share = profile.getByRole("checkbox", { name: "允许模型参考本人工作量统计" })
    await expect(share).not.toBeChecked()
    await share.check()
    await profile.getByLabel("新计划默认顺序").selectOption("time")
    await verify(p, "context")
    await button(profile, "完成设置").click()
    const answer = await ask(p, plan)
    expect(answer.model_calls.map((c: { scope: string }) => c.scope)).toEqual([
      "context_counts",
      "plan_counts",
    ])
    expect(answer.proof.agenda.filters).toEqual({ scope: "mine", from_on: day(), through: day(2) })
    await expect(current.locator(".pf-model-receipt")).toHaveCount(2)
    await expect(current.locator(".pf-schedule-advice")).toContainText("模型建议")
    const lead = current.locator(".pf-plan-first")
    await expect(lead).toHaveAttribute("href", answer.proof.rows[0].to)
    await expect(lead).toContainText(answer.proof.rows[0].value)
    await expect(lead).toContainText(answer.proof.schedule.first.reason)
    await expect(current).toContainText("核对出口提单 " + token)
    await expect(current).not.toContainText("区间外 " + token)
    await verify(p, "desktop")
    await current.locator(".pf-worklist-top a").click()
    await expect(p.getByLabel("到期日从")).toHaveValue(day())
    await expect(p.getByLabel("到期日到")).toHaveValue(day(2))
    await expect(p.locator(".agenda-list")).toContainText("追踪舱位 " + token)
    await p.setViewportSize({ width: 375, height: 812 })
    await p.reload()
    await button(p, "打开助手").click()
    await button(chat, "全屏办理").click()
    await button(chat, "记录").click()
    await chat.getByLabel("搜索对话").fill("未来三天我有哪些事情")
    await chat.locator(".pf-history .pf-row").filter({ hasText: plan }).first().click()
    await expect(current).toContainText("核对出口提单 " + token)
    const away = await ask(p, "如果我 " + day(2) + " 请假呢？")
    expect(away.work.uid).toBe(answer.work.uid)
    expect(away.proof.schedule.away).toBe(day(2))
    await expect(lead).toHaveAttribute("href", away.proof.schedule.handover[0].to)
    await expect(lead).toContainText("先核对交接")
    await expect(current.locator(".pf-schedule-cover")).toContainText(assignment.number)
    await expect(current).toContainText("未登记请假")
    await verify(p, "mobile")
    await button(chat, "问答上下文").click()
    await expect(share).toBeChecked()
    await expect(profile.locator(".pf-context-plan")).toContainText(day() + " 至 " + day(2))
    await expect(profile.locator(".pf-context-plan")).toContainText("假设请假日 " + day(2))
    await tools.locator("summary").click()
    await expect(tools).toContainText("本人待办")
    await verify(p, "mobile-tools")
    await tools.locator("summary").click()
    await expect(profile.getByLabel("新计划默认顺序")).toHaveValue("time")
    await share.uncheck()
    await verify(p, "mobile-context")
    await button(profile, "完成设置").click()
    const clear = await ask(p, "取消请假假设")
    expect(clear.proof.schedule.away).toBe("")
    expect(clear.model_calls).toHaveLength(1)
    expect(clear.agent.shared_counts).toBe(false)
    expect(clear.proof.schedule.advice.origin).toBe("local")
    const record = await currentRecord(p, "/tasks/" + assignment.id)
    expect(record.version).toBe(assignment.version)
    expect(record.owner).toBe(me.id)
    expect(record.due_on).toBe(day(2))
  } finally {
    await add("team", { action: "ai", active: false })
  }
})

test("a local plan links to the matching dates and prepares a reviewable handover without assigning", async ({
  page: p,
  add,
}) => {
  const members: Member[] = await currentRecord(p, "/team")
  const owner = members.find((m) => m.username === "lin.test")!
  const task = await add("tasks", {
    title: "核对飞机落地时间 " + unique(),
    owner: owner.id,
    due_on: day(1),
  })
  await p.setViewportSize({ width: 390, height: 845 })
  await p.goto("/tasks")
  await button(p, "打开助手").click()
  const chat = dialog(p)
  await button(chat, "全屏办理").click()
  const current = chat.locator(".answer").last()
  const initial = await ask(p, "安排我未来三天的工作")
  expect(initial.mode).toBe("local")
  await button(current, "模拟一天请假").click()
  await current.getByLabel("假设请假日期").fill(day(1))
  await button(current, "重新安排").click()
  const row = current.locator(".pf-schedule-cover > div").filter({ hasText: task.number })
  await expect(row).toHaveCount(1)
  await verify(p, "cover")
  await button(row, "准备交接草稿").click()
  await expect(chat.locator(".pf-brief").first()).toContainText(task.number)
  await expect(chat.getByRole("combobox").first()).toBeVisible()
  const check = await currentRecord(p, "/tasks/" + task.id)
  expect(check.owner).toBe(owner.id)
  expect(check.version).toBe(task.version)
  await fit(p)
})
