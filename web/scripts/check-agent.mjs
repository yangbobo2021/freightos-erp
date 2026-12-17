// SPDX-FileCopyrightText: 2026 yangbobo2021
// Launched only by scripts/check_agent.py. Do not introduce browser or network stubs here.
import { readFileSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { chromium, expect as baseExpect } from "@playwright/test"

const setup = JSON.parse(readFileSync(0, "utf8"))
const { credentials, fixture, origin, output, live, journeys, channel } = setup
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) throw Error("A disposable loopback server is required.")
const expect = baseExpect.configure({ timeout: 12000 })
const browser = await chromium.launch({ channel: channel === "chrome" ? "chrome" : undefined })
const responses = [],
  faults = []
const rfq = "/rfqs/" + fixture.rfq.id
const both = "比选有效运价如何在系统中操作？\n向供应商询价在系统中如何操作？"
const panel = (p) => p.getByRole("dialog").last()
const button = (p, name) => p.getByRole("button", { name, exact: true })
let stage = "start"
function step(name) {
  stage = name
  console.log(new Date().toISOString(), name)
}
function save() {
  writeFileSync(join(output, "browser.json"), JSON.stringify(responses, null, 2) + "\n")
}
async function shot(p, name, target) {
  if (target) await target.scrollIntoViewIfNeeded()
  await p.screenshot({ path: join(output, name + ".png"), animations: "disabled" })
  await expect
    .poll(() => p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth))
    .toBeLessThanOrEqual(1)
}
async function screen(phone = false) {
  const ctx = await browser.newContext({
    baseURL: origin,
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
    viewport: phone ? { width: 375, height: 812 } : { width: 1600, height: 1120 },
    isMobile: phone,
    hasTouch: phone,
    deviceScaleFactor: 1,
  })
  const p = await ctx.newPage()
  p.setDefaultTimeout(14000)
  p.on("pageerror", () => faults.push(stage))
  const profile = await (await p.request.get("/api/session/")).json()
  const auth = await p.request.post("/api/session/", {
    headers: { "X-CSRFToken": profile.csrf },
    data: { ...credentials, action: "login" },
  })
  expect(auth.status()).toBe(200)
  const session = await auth.json()
  expect(session.workspaces.length).toBe(1)
  expect(session.workspaces[0].name).toContain("虚构培训")
  return p
}

async function controls(p, fromReply) {
  step("verify tariff entry and actual form")
  if (fromReply) {
    await fromReply.locator('[data-capability="rfq.rates"] a').first().click()
    await expect(p.locator(".rq-focus")).toContainText("对客报价")
    await p.locator(".rq-row").filter({ hasText: fixture.rfq.number }).click()
  } else await p.goto(rfq + "#customer-offers")
  await expect(p).toHaveURL(origin + rfq + "#customer-offers")
  await expect(p.locator("#customer-offers")).toBeInViewport()
  await button(p, "创建报价").click()
  const form = panel(p)
  await expect(form.locator(".rate-list")).toContainText("可用运价")
  const rate = form.locator(".rate-list button").filter({ hasText: "Sample Air" })
  await expect(rate).toContainText("2.30")
  await expect(rate).toContainText("4.20")
  await shot(p, "rates", rate)
  await rate.click()
  await expect(form.locator("form")).toBeVisible()
  await p.keyboard.press("Escape")
  step("verify supplier draft and contact controls")
  if (fromReply) {
    await fromReply.locator('[data-capability="rfq.supplier"] a').first().click()
    await expect(p.locator(".rq-focus")).toContainText("采购询价与比选")
    await p.locator(".rq-row").filter({ hasText: fixture.rfq.number }).click()
  } else await p.goto(rfq + "#suppliers")
  await expect(p).toHaveURL(origin + rfq + "#suppliers")
  const section = p.locator("#suppliers")
  await expect(section).toBeInViewport()
  await section.locator("summary").filter({ hasText: "供应商询价草稿" }).click()
  await expect(button(section, "复制草稿")).toBeEnabled()
  await expect(section).toContainText("CNPVG")
  await shot(p, "suppliers", button(section, "复制草稿"))
  await button(section, "登记供应商询价").click()
  await expect(panel(p).locator("form")).toBeVisible()
  await shot(p, "contact")
  await p.keyboard.press("Escape")
}

async function prepare() {
  step("open isolated desktop and phone")
  const p = await screen()
  await controls(p)
  const phone = await screen(true)
  await phone.goto(rfq)
  await button(phone, "打开助手").click()
  await button(panel(phone), "全屏办理").click()
  await expect(panel(phone).getByLabel("业务问题")).toBeVisible()
  await shot(phone, "mobile")
}

async function chat(p, url, { phone = false, resume = false } = {}) {
  await p.goto(url)
  await button(p, "打开助手").click()
  const chat = panel(p)
  if (phone) await button(chat, "全屏办理").click()
  if (resume) {
    await button(chat, "记录").click()
    await chat.getByLabel("搜索对话").fill("比选有效运价如何")
    await chat.locator(".pf-history .pf-row").filter({ hasText: "比选有效运价如何" }).first().click()
    await expect(chat.locator(".answer").first().locator(".pf-goal")).toHaveCount(2)
    await expect(p).toHaveURL(origin + rfq)
    await expect(chat.locator(".context-line")).toContainText("已选 1 条")
  }
  // The workspace capability arrives asynchronously, including after restoring a thread.
  const toggle = chat.getByRole("button", { name: /切到 AI|切回本地/ })
  await expect(toggle).toBeEnabled()
  if ((await toggle.getAttribute("aria-pressed")) === "false") await toggle.click()
  await expect(chat.getByRole("button", { name: /切回本地/ })).toContainText("glm-5.3-flash")
  return chat
}

async function ask(p, id, text, count = 1, destination = "", phoneTarget = "") {
  step("question " + id)
  const chat = panel(p)
  const previous = await chat.locator(".answer").count()
  await chat.getByLabel("业务问题").fill(text)
  const [reply] = await Promise.all([
    p.waitForResponse((r) => r.url() === origin + "/api/assist/" && r.request().method() === "POST", {
      timeout: 145000,
    }),
    button(chat, "提问").click(),
  ])
  expect(reply.ok(), "HTTP " + reply.status()).toBeTruthy()
  const data = await reply.json()
  const result = {
    id,
    question: text,
    answer: data.answer,
    goals: data.agent?.goals,
    choices: data.agent?.choices,
    time: data.agent?.now,
    mode: data.mode,
    protocol: data.agent?.version,
    degraded: !!(data.degraded || data.review_failed),
    editableAction:
      !!data.interaction &&
      (!destination ||
        !!data.interaction.draft ||
        !!data.interaction.form ||
        data.interaction.level !== 1),
    ...(destination ? { interaction: data.interaction, start: data.agent?.screen?.subject } : {}),
    today: data.agent?.today,
    agendaCount: data.proof?.agenda?.total,
    ownership: data.proof?.ownership,
    comparison: data.proof?.rfq?.comparison,
    rows: data.proof?.rows?.map(({ label, value, note, to }) => ({ label, value, note, to })),
    calls: data.model_calls || [],
    pending: data.agent?.pending,
    passed: false,
  }
  responses.push(result)
  save()
  if (phoneTarget) {
    await expect(p).toHaveURL(origin + phoneTarget)
    await expect(chat).toBeHidden()
    // A route can change while the previous lazy-loaded panel is still painted.
    // A visible h1 alone is not evidence that this destination has rendered.
    const title = { inbox: "委托收件箱", "work.air-files": "航空档案" }[destination]
    expect(title).toBeTruthy()
    const heading = p.locator("main h1")
    await expect(heading).toContainText(title)
    await expect(heading).toBeInViewport()
    result.heading = await heading.innerText()
    await shot(p, id + "-page")
    await button(p, "打开助手").click()
  }
  await expect(chat.locator(".answer")).toHaveCount(previous + 1)
  const current = chat.locator(".answer").last()
  await expect(current).toBeVisible()
  if (phoneTarget) {
    await expect(current.locator("[data-view-key]")).toBeInViewport()
    await expect(current.locator(".pf-goal .prose").last()).toBeInViewport()
  }
  await shot(p, id)
  expect(data.mode).toBe("bigmodel")
  expect(data.degraded || data.review_failed).toBeFalsy()
  expect(data.agent.version).toBe(2)
  if (destination) {
    expect(data.interaction, "No typed navigation for " + destination).toBeDefined()
    expect(data.interaction.level).toBe(1)
    expect(data.interaction.view.destination).toBe(destination)
    expect(data.interaction.operations).toEqual([{ op: "open", view: destination }])
    expect(result.editableAction).toBe(false)
  } else expect(data.interaction).toBeUndefined()
  expect(data.model_calls.map((c) => c.scope)).toEqual(
    count === 2 ? ["context", "tool_results"] : ["context"],
  )
  for (const call of data.model_calls) {
    expect(call.model).toBe("glm-5.3-flash")
    expect(call.provider).toBe("bigmodel")
    expect(call.status).toBe("returned")
    await expect(current.getByRole("link", { name: new RegExp("AI-" + call.id + "\\b") })).toBeVisible()
  }
  expect(data.agent.pending, "The application reported a gap.").toBe(0)
  expect(result.goals.every((g) => g.status === "grounded")).toBeTruthy()
  await expect(current.locator(".pf-goal")).toHaveCount(result.goals.length)
  return { current, result, data }
}

async function enquiry() {
  const desktop = await screen()
  await chat(desktop, "/rfqs")
  const first = await ask(desktop, "dual", both)
  expect(first.result.goals).toHaveLength(2)
  expect(first.result.choices.map((c) => c.key)).toEqual(["rfq.rates", "rfq.supplier"])
  const cards = first.current.locator(".pf-goal")
  for (const [i, word] of ["可用运价", "供应商询价草稿"].entries()) {
    await expect(cards.nth(i)).toContainText(word)
    await expect(cards.nth(i).locator(".pf-explanation")).toBeVisible()
  }
  expect(first.result.answer).toContain("回填")
  expect(first.result.answer).toContain("不会发信")
  expect(first.result.answer).toContain("外部渠道")
  await expect(cards.last()).toContainText("登记供应商询价")
  await controls(desktop, first.current)
  await expect(panel(desktop).locator(".pf-head small")).toContainText("比选有效运价如何")
  await button(panel(desktop), "关闭").click()
  await expect(panel(desktop)).toBeHidden()
  first.result.passed = true
  save()
  await desktop.context().close()
  step("new phone login and resume")
  const mobile = await screen(true)
  const phone = await chat(mobile, "/", { phone: true, resume: true })
  const next = await ask(mobile, "draft", "第二个，替我准备一份给对方的邮件草稿，先别发也别登记。")
  expect(next.data.work.uid).toBe(first.data.work.uid)
  const document = next.current.locator(".pf-document")
  await expect(document).toContainText("CNPVG")
  await expect(document).toContainText("DEFRA")
  await expect(document).not.toContainText("星桥样品贸易")
  await expect(document).not.toContainText("4.20")
  await expect(next.current.locator('[data-capability="rfq.supplier"]')).toContainText(
    fixture.rfq.number,
  )
  await shot(mobile, "draft-contents", document)
  await button(phone, "继续编辑草稿").click()
  const editor = phone.getByLabel("工作笔记")
  const revised = "请一并确认最早可用航班。\n" + (await editor.inputValue())
  await editor.fill(revised)
  await button(phone, "对话").click()
  await button(phone, "关闭").click()
  await expect(phone).toBeHidden()
  await mobile.context().close()
  step("third login and verify persisted handover")
  const fresh = await screen()
  const desk = await chat(fresh, "/", { resume: true })
  await button(desk, "办理").click()
  await expect(desk.getByLabel("工作笔记")).toHaveValue(revised)
  await shot(fresh, "resumed", desk.getByLabel("工作笔记"))
  next.result.sameThread = next.data.work.uid === first.data.work.uid
  next.result.editRestored = (await desk.getByLabel("工作笔记").inputValue()) === revised
  next.result.passed = true
  save()
  await fresh.context().close()
}

async function comparison() {
  const p = await screen()
  const desk = await chat(p, rfq)
  await button(desk, "问答上下文").click()
  const consent = desk.getByRole("checkbox", { name: "允许模型回查工具依据" })
  await expect(consent).not.toBeChecked()
  await consent.check()
  await button(desk, "完成设置").click()
  const { current, result, data } = await ask(
    p,
    "bids",
    "这两家能赶上交期吗，哪家能更早到？比最便宜的贵多少？只比一下，别改报价。",
    2,
  )
  expect(data.proof.rfq.comparison).toBe("cost_speed_tradeoff")
  expect(data.proof.rows).toHaveLength(2)
  for (const row of data.proof.rows) expect(row.note).toContain("预计满足交期")
  for (const text of [
    "蓝帆样品航运",
    "蒲公英航空",
    "早 2 天",
    "USD 65.10",
    fixture.deliver_by,
    "采购附加费",
    "562.50",
    "627.60",
  ])
    await expect(current).toContainText(text)
  expect(result.goals.some((g) => g.reviewed && g.text)).toBeTruthy()
  await expect(current.locator(".pf-explanation").first()).toBeVisible()
  await shot(p, "tradeoff", current.locator(".pf-goals"))
  result.passed = true
  save()
  await p.context().close()
}

async function finance() {
  const p = await screen()
  await chat(p, "/remittances/" + fixture.bank.id)
  const { current, result } = await ask(p, "impact", "这笔收款核销错了。我想先看影响，再决定是否冲销。")
  await expect(current).toContainText(fixture.bank.number)
  await expect(current).toContainText("105.09")
  const preview = current.locator(".pf-impact")
  await expect(preview).toContainText("尚未执行")
  await expect(preview.locator("dd")).toHaveText(["USD 50.00 → USD 85.08", "USD 0.00 → USD 70.01"])
  await expect(current).toContainText("不划转银行资金")
  await shot(p, "impact-detail", preview)
  await current.locator('[data-capability="cash.reverse"] a').first().click()
  await expect(button(p, "冲销整笔流水")).toBeEnabled()
  result.passed = true
  save()
  await p.context().close()
}

async function language() {
  const p = await screen()
  await chat(p, "/rfqs")
  const { current, result } = await ask(
    p,
    "new-words",
    "如果手里没有价，我想找承运人要个数；已有合同价又该去哪里挑？",
  )
  expect(result.choices.map((c) => c.key)).toEqual(["rfq.supplier", "rfq.rates"])
  const cards = current.locator(".pf-goal")
  await expect(cards).toHaveCount(2)
  await expect(cards.first()).toContainText("复制草稿")
  await expect(cards.last()).toContainText("可用运价")
  result.passed = true
  save()
  await p.context().close()
}

async function freight() {
  const p = await screen()
  await chat(p, "/work")
  const text =
    "For an open air file, where do I request airline space? Where do I record the shipping line's response to our ocean booking? How do I check the actual gross profit report?"
  const { current, result } = await ask(p, "freight", text)
  const keys = ["air.space", "ocean.confirm", "profit.report"]
  expect(result.choices.map((c) => c.key)).toEqual(keys)
  for (const [i, label] of ["智能选路", "登记订舱回执", "实际业务毛利"].entries()) {
    const card = current.locator('[data-capability="' + keys[i] + '"]')
    await expect(card).toContainText(label)
    await card.getByRole("link").first().click()
    await expect(p).toHaveURL(
      new RegExp(["/work/air-files", "/work/ocean-bookings", "/analytics\\?report=profit"][i]),
    )
    await expect(p.locator("main")).toContainText(["航空档案", "海运订舱", "业务毛利"][i])
    await shot(p, "feature-" + i, card)
  }
  result.passed = true
  save()
  await p.context().close()
}

async function work() {
  const p = await screen()
  await chat(p, "/")
  const { current, result, data } = await ask(
    p,
    "work",
    "我是谁？今天几月几日？今天有哪些任务需要我跟踪处理？",
  )
  const tools = result.goals.flatMap((g) => g.reads.map((r) => r.tool))
  for (const name of ["get_me", "get_business_calendar", "get_my_tasks"]) expect(tools).toContain(name)
  expect(data.agent.today).toBe(fixture.today)
  expect(data.proof.agenda.total).toBeGreaterThanOrEqual(1)
  await expect(current).toContainText("林航")
  await expect(current).toContainText(fixture.task)
  const [y, m, d] = fixture.today.split("-").map(Number)
  await expect(current).toContainText(y + "年" + m + "月" + d + "日")
  await shot(p, "work-data", current.locator(".pf-goals"))
  result.passed = true
  save()
  await p.context().close()
}

async function ownership() {
  const desk = await screen()
  const { dispatch, handle } = fixture.duties
  await chat(desk, "/rfqs")
  await expect(desk.locator("a.rq-row")).toHaveCount(3)
  const first = await ask(desk, "source-duty", "这里的待询运价，需要怎么继续处理？是谁需要负责处理？")
  const holder = ({ number, member, span, capacity }) => ({ number, member, span, capacity })
  expect(first.result.ownership).toMatchObject({
    scope: "desk",
    count: 1,
    visible: 3,
    stage: "source",
    holders: [holder(dispatch)],
  })
  const actions = first.current.locator(
    '.pf-goal [data-capability="rfq.rates"],.pf-goal [data-capability="rfq.supplier"]',
  )
  await expect(actions.first()).toBeVisible()
  const owner = first.current.locator(".pf-goal-reading").filter({ hasText: dispatch.number })
  await expect(owner).toContainText(dispatch.name)
  await expect(owner).toContainText("负责分派")
  await expect(owner).toContainText("分派期限")
  await shot(desk, "duty-proof", owner)
  step("check an actual procedure and then the supplier work area")
  const procedure = actions.first().locator("a").first()
  const href = await procedure.getAttribute("href")
  expect(["/rfqs?focus=suppliers", "/rfqs?focus=customer-offers"]).toContain(href)
  await procedure.click()
  await expect(desk.locator(".rq-focus")).toBeFocused()
  const location = "/rfqs/" + dispatch.id + "#suppliers"
  const link = first.current.locator('a[href="' + location + '"]').first()
  await expect(link).toBeVisible()
  for (let i = 0; i < 2; i++) {
    if (i) await desk.locator(".rq-detail h1").scrollIntoViewIfNeeded()
    await link.click()
    await expect(desk).toHaveURL(origin + location)
    await expect(desk.locator("#suppliers")).toBeInViewport()
    await expect(desk.locator("#suppliers")).toBeFocused()
    await expect(button(desk, "登记供应商询价")).toBeEnabled()
  }
  await shot(desk, "duty-step")
  first.result.visited = desk.url().slice(origin.length)
  first.result.passed = true
  save()
  await desk.context().close()
  step("open a handled enquiry on the phone")
  const phone = await screen(true)
  await chat(phone, rfq, { phone: true })
  const second = await ask(phone, "assigned-duty", "这票接下来该找哪位同事推进，最迟什么时候跟进？")
  expect(second.result.ownership).toMatchObject({ scope: "inbox", count: 1, holders: [holder(handle)] })
  const answer = second.current.locator(".pf-goal-reading").filter({ hasText: handle.number })
  await expect(answer).toContainText(handle.name)
  await expect(answer).toContainText("负责经办")
  await expect(answer).toContainText(/期限.*\d{2}:\d{2}/)
  await shot(phone, "duty-answer", answer)
  const history = "/responsibilities/enquiry/" + handle.id
  await second.current
    .locator('a[href="' + history + '"]')
    .first()
    .click()
  await expect(phone).toHaveURL(origin + history)
  await expect(phone.locator(".ow-profile")).toContainText(handle.name)
  await expect(phone.locator(".ow-profile")).toBeInViewport()
  await shot(phone, "duty-mobile")
  second.result.visited = phone.url().slice(origin.length)
  second.result.passed = true
  save()
  await phone.context().close()
}

async function navigation() {
  const exact = "打开客户询价视图。"
  const desk = await screen()
  await chat(desk, "/explore")
  const first = await ask(desk, "nav-rfq", exact, 1, "rfqs")
  const uid = first.data.work.uid
  async function confirm(turn, p, path, target, phone = false) {
    await expect(p).toHaveURL(origin + path)
    await expect(target).toBeVisible()
    expect(turn.data.work.uid).toBe(uid)
    const goal = turn.result.goals.find((g) => g.kind === "open")
    const key = turn.data.interaction.view.destination
    expect(goal.proposed_view).toBe(key)
    expect(["label", "semantic"]).toContain(goal.binding)
    expect(goal.navigation).toEqual(turn.data.interaction.view)
    expect(goal.reads[0].tool).toBe("open_view")
    expect(goal.reads[0].to).toBe(path)
    const jump = turn.current.locator('[data-view-key="' + key + '"]')
    await expect(jump).toBeVisible()
    turn.result.sameThread = true
    turn.result.phone = phone
    turn.result.visited = new URL(p.url()).pathname + new URL(p.url()).search
    turn.result.passed = true
    save()
  }
  await confirm(first, desk, "/rfqs", desk.locator(".rq-desk h1"))
  await expect(desk.locator('.rail [aria-current="page"]')).toContainText("客户询价")
  await shot(desk, "nav-desk")
  const second = await ask(
    desk,
    "nav-dwell",
    "请带我去查看任务流转耗时的地方。",
    1,
    "ownership.analysis",
  )
  await confirm(second, desk, "/responsibilities?tab=analysis", desk.locator(".ow-board .ow-toolbar"))
  await expect(desk.locator('.ow-tabs [aria-current="page"]')).toContainText("停留分析")
  await shot(desk, "nav-analysis")
  await desk.context().close()
  step("continue the same task on another device")
  const phone = await screen(true)
  const chatBox = await chat(phone, "/", { phone: true })
  await button(chatBox, "记录").click()
  await chatBox.getByLabel("搜索对话").fill("打开客户询价视图")
  await chatBox.locator(".pf-history .pf-row").filter({ hasText: "打开客户询价视图" }).first().click()
  await expect(phone).toHaveURL(origin + "/responsibilities?tab=analysis")
  await expect(chatBox.locator(".answer")).toHaveCount(2)
  await shot(phone, "nav-restored")
  const third = await ask(phone, "nav-inbox", "请切换到委托收件箱。", 1, "inbox", "/inbox")
  await confirm(third, phone, "/inbox", phone.locator("main h1"), true)
  const fourth = await ask(
    phone,
    "nav-air",
    "打开空运中心。今天是几月几日？",
    1,
    "work.air-files",
    "/work/air-files",
  )
  await confirm(fourth, phone, "/work/air-files", phone.locator(".work-board h1"), true)
  expect(fourth.result.goals.flatMap((g) => g.reads.map((r) => r.tool))).toContain(
    "get_business_calendar",
  )
  const [y, m, d] = fixture.today.split("-").map(Number)
  await expect(fourth.current).toContainText(y + "年" + m + "月" + d + "日")
  await phone.context().close()
}

async function exercise() {
  const operations = { enquiry, comparison, finance, language, freight, work, ownership, navigation }
  const failed = []
  for (const item of journeys) {
    try {
      await operations[item]()
    } catch (e) {
      failed.push(item)
      console.error(
        "Check failed",
        item,
        stage,
        String(e).replaceAll(credentials.password, "[redacted]").slice(0, 880),
      )
      for (const [i, ctx] of browser.contexts().entries()) {
        const page = ctx.pages().at(-1)
        if (page)
          await page
            .screenshot({ path: join(output, "failed-" + item + "-" + i + ".png") })
            .catch(() => {})
        await ctx.close()
      }
    }
  }
  if (failed.length) throw Error("Unverified journeys " + failed.join(", "))
}

try {
  if (live) await exercise()
  else await prepare()
  expect(faults).toEqual([])
  step("verified")
} catch (e) {
  console.error(
    "Failed at",
    stage,
    String(e).replaceAll(credentials.password, "[redacted]").slice(0, 900),
  )
  for (const [i, c] of browser.contexts().entries()) {
    const p = c.pages().at(-1)
    if (p) await p.screenshot({ path: join(output, "failed-" + i + ".png") }).catch(() => {})
  }
  process.exitCode = 1
} finally {
  save()
  await browser.close()
}
