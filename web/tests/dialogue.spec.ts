// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import {
  test,
  button,
  dialog,
  save,
  fit,
  unique,
  fixtureProvider as provider,
  fixtureModel as model,
} from "./support"

const glm = provider === "bigmodel"

async function picture(p: Page, key: string) {
  await fit(p)
  if (process.env.PORTFOLD_ACCEPTANCE_IMAGES === "1")
    await p.screenshot({ path: "../.local/glm-verification/" + key + ".png", animations: "disabled" })
}

async function ask(p: Page, text: string) {
  const chat = dialog(p)
  await chat.getByLabel("业务问题").fill(text)
  const wait = p.waitForResponse(
    (r) => r.url().endsWith("/api/assist/") && r.request().method() === "POST",
  )
  await button(chat, "提问").click()
  const response = await wait
  expect(response.ok()).toBeTruthy()
  await expect(chat.locator(".exchange").last().locator(".answer")).toBeVisible()
  return response.json()
}

test("An unconnected assistant supports greetings and a spoken menu choice on desktop and phone", async ({
  page: p,
  add,
}) => {
  await add("team", { action: "ai", active: false })
  const buyer = await add("customers", { name: "演练货主 " + unique() })
  await add("shipments", {
    customer: buyer.id,
    origin: "CNPVG",
    destination: "USLAX",
    mode: "air",
    direction: "export",
    equipment: "LOOSE",
    quantity: 1,
    weight: "42",
  })
  await p.goto("/tasks")
  await button(p, "打开助手").click()
  const chat = dialog(p)
  if (process.env.PORTFOLD_BROWSER_PROVIDER === "none") {
    await expect(chat.locator(".pf-model-state")).toContainText("服务器未配置外部模型")
    await chat.getByRole("link", { name: "连接设置" }).click()
    await expect(p.locator(".pf-config-help")).toContainText("scripts/configure_glm.py")
    await expect(button(p, "测试模型连接")).toHaveCount(0)
    await expect(button(p, "启用外部模型")).toHaveCount(0)
    await picture(p, "local-setup")
    await p.goto("/tasks")
    await button(p, "打开助手").click()
  }
  const hello = await ask(p, "你好")
  expect(hello.mode).toBe("local")
  expect(hello.answer).toContain("港序")
  const options = await ask(p, "我可以做什么？")
  expect(options.answer).not.toBe(hello.answer)
  expect(options.guidance.options[1].key).toBe("volume")
  await picture(p, "local-welcome")
  await p.setViewportSize({ width: 375, height: 812 })
  await button(chat, "全屏办理").click()
  await picture(p, "local-phone")
  const volume = await ask(p, "第二个")
  expect(Number(volume.proof.report.value)).toBeGreaterThan(0)
  const byClient = await ask(p, "按客户")
  expect(byClient.proof.report.value).toBe(volume.proof.report.value)
  expect(byClient.proof.report.scope.group).toBe("customer")
  const filtered = await ask(p, "只看空运出口")
  expect(filtered.proof.report.scope.f_mode).toBe("air")
  expect(filtered.proof.report.scope.f_direction).toBe("export")
  expect(Number(filtered.proof.report.value)).toBeGreaterThan(0)
  for (const reply of [hello, options, volume, byClient, filtered]) {
    expect(reply.mode).toBe("local")
    expect(reply.model_call).toBeUndefined()
  }
  await picture(p, "local-phone-data")
})

test("An office selects its provider, verifies a greeting and follows a suggestion into a live report", async ({
  page: p,
  add,
}) => {
  const company = await add("customers", { name: "培训空运 " + unique() })
  await add("shipments", {
    customer: company.id,
    origin: "CNPVG",
    destination: "USLAX",
    mode: "air",
    direction: "export",
    equipment: "LOOSE",
    quantity: 1,
    weight: "45",
    reference: unique(),
  })
  await add("team", { action: "ai", active: false })
  try {
    await p.goto("/tasks")
    await button(p, "打开助手").click()
    const chat = dialog(p)
    await expect(chat.locator(".pf-model-state")).toContainText("本机构尚未启用")
    const first = await ask(p, "你好")
    expect(first.mode).toBe("local")
    expect(first.answer).toContain("港序")
    await chat.getByRole("link", { name: "连接设置" }).click()
    await expect(p.locator("#assistant-model")).toContainText(model)
    await button(p, "启用外部模型").click()
    await expect(dialog(p)).toContainText(glm ? "智谱" : "OpenAI")
    await expect(dialog(p)).toContainText(model)
    await save(p)
    await button(p, "测试模型连接").click()
    await expect(p.locator(".pf-connected")).toContainText("已通过回复校验")
    await expect(p.locator(".pf-check-model")).toContainText("测试不会切换助手的问答模式")
    await picture(p, "provider-test")
    await p.goto("/tasks")
    await button(p, "打开助手").click()
    await chat.getByRole("button", { name: /切到 AI/ }).click()
    const selected = chat.getByRole("button", { name: /切回本地/ })
    await expect(selected).toContainText(model)
    await button(chat, "关闭").click()
    await button(p, "打开助手").click()
    await expect(selected).toHaveAttribute("aria-pressed", "true")
    await p.reload()
    await button(p, "打开助手").click()
    await expect(selected).toContainText(model)
    await expect(chat.locator(".chat-footer small")).toContainText(glm ? "智谱" : "OpenAI")
    const hello = await ask(p, "你好")
    expect(hello.mode).toBe(provider)
    expect(hello.model_call.model).toBe(model)
    expect(hello.model_call.scope).toBe("context")
    expect(hello.agent.shared_counts).toBe(false)
    await expect(chat.locator(".pf-model-origin").last()).toContainText(model)
    await expect(chat.getByRole("link", { name: "回执 AI-" + hello.model_call.id })).toHaveAttribute(
      "href",
      "/audit/" + hello.model_call.id,
    )
    await button(chat, "新对话").click()
    await expect(chat.getByLabel("业务问题")).toBeEmpty()
    await expect(selected).toContainText(model)
    const reply = await ask(p, "我可以做什么？")
    expect(reply.mode).toBe(provider)
    expect(reply.work.uid).not.toBe(hello.work.uid)
    expect(reply.guidance.options.map((o: { key: string }) => o.key)).toEqual([
      "priorities",
      "volume",
      "bills",
    ])
    const options = chat.locator(".pf-next-reads").last()
    await expect(options.getByRole("button")).toHaveCount(3)
    await picture(p, "model-guidance")
    const read = p.waitForResponse((r) => r.url().endsWith("/api/assist/"))
    await options.getByRole("button", { name: "本月票量按运输方式" }).click()
    const data = await (await read).json()
    expect(data.mode).toBe("local")
    expect(data.model_call).toBeUndefined()
    expect(Number(data.proof.report.value)).toBeGreaterThan(0)
    await expect(chat.locator(".answer").last()).toContainText("本地规则")
    await expect(chat.locator(".answer").last()).toContainText("未调用模型")
    await expect(selected).toContainText(model)
    const filtered = await ask(p, "只看空运出口")
    expect(filtered.proof.report.scope.f_mode).toBe("air")
    expect(filtered.proof.report.scope.f_direction).toBe("export")
    await picture(p, "local-data")
    const work = await ask(p, "今天有哪些任务需要我跟踪处理？")
    expect(work.mode).toBe(provider)
    expect(work.model_call.model).toBe(model)
    expect(work.proof.agenda.filters).toEqual({ scope: "mine", window: "due" })
    await expect(chat.locator(".pf-model-origin").last()).toContainText("本地查待办")
    const late = await ask(p, "只看逾期的")
    expect(late.mode).toBe("local")
    expect(late.proof.agenda.filters).toEqual({ scope: "mine", window: "late" })
    expect(late.model_call).toBeUndefined()
    await expect(chat.locator(".answer").last()).toContainText("本地查询 · 待处理事项")
    await p.goto("/studio")
    const goal = p.locator(".plan-box")
    await goal.getByLabel("业务目标").fill("今天有哪些任务需要我跟踪处理？")
    await goal.getByLabel("处理方式").selectOption("query")
    const auto = p.waitForResponse((r) => r.url().endsWith("/api/assist/"))
    await goal.getByRole("button", { name: "查询", exact: true }).click()
    const once = await auto
    expect(once.request().postDataJSON().mode).toBe("local")
    expect((await once.json()).model_call).toBeUndefined()
    await expect(selected).toContainText(model)
    const second = await p.context().newPage()
    await second.goto("/tasks")
    await button(second, "打开助手").click()
    await expect(dialog(second).getByRole("button", { name: /切回本地/ })).toContainText(model)
    await dialog(second)
      .getByRole("button", { name: /切回本地/ })
      .click()
    await expect(chat.getByRole("button", { name: /切到 AI/ })).toBeVisible()
    await second.close()
    await p.reload()
    await button(p, "打开助手").click()
    await expect(chat.getByRole("button", { name: /切到 AI/ })).toBeVisible()
  } finally {
    await add("team", { action: "ai", active: false })
  }
})

test("A phone distinguishes an external timeout from a verified reply even after provider disablement", async ({
  page: p,
  add,
}) => {
  await add("team", { action: "ai", active: true, provider })
  try {
    await p.setViewportSize({ width: 375, height: 812 })
    await p.goto("/tasks")
    await button(p, "打开助手").click()
    const chat = dialog(p)
    await chat.getByRole("button", { name: /切到 AI/ }).click()
    const trigger = await ask(p, "你能做什么？")
    expect(trigger.degraded).toBe(true)
    expect(trigger.mode).toBe("local")
    expect(trigger.model_call.failure).toBe("timeout")
    await expect(chat).toContainText("模型响应超时")
    await expect(chat).toContainText("模型未成功返回")
    await picture(p, "mobile-fallback")
    await button(chat, "全屏办理").click()
    await button(chat, "新对话").click()
    await expect(chat.getByRole("button", { name: /切回本地/ })).toContainText(model)
    await button(chat, "记录").click()
    await chat.getByLabel("搜索对话").fill("你能做什么")
    await chat.locator(".pf-history .pf-row").filter({ hasText: "你能做什么" }).first().click()
    await expect(chat).toContainText("模型响应超时")
    await expect(chat.getByRole("button", { name: /切回本地/ })).toContainText(model)
    const again = await ask(p, "我可以做什么？")
    expect(again.model_call.status).toBe("returned")
    await expect(chat.locator(".pf-model-origin").last()).toContainText(model)
    await expect(chat.locator(".pf-next-reads").last().getByRole("button")).toHaveCount(3)
    await picture(p, "mobile-guidance")
    await add("team", { action: "ai", active: false })
    await p.reload()
    await button(p, "打开助手").click()
    await button(chat, "记录").click()
    await chat.getByLabel("搜索对话").fill("你能做什么")
    await chat.locator(".pf-history .pf-row").filter({ hasText: "你能做什么" }).first().click()
    await expect(chat.locator(".pf-model-state")).toContainText("本机构尚未启用")
    await expect(chat.locator(".pf-model-origin").last()).toContainText(model)
    await expect(chat).toContainText("模型响应超时")
    const local = await ask(p, "第二个")
    expect(local.mode).toBe("local")
    expect(local.proof.report.metric).toBe("jobs")
    await fit(p)
  } finally {
    await add("team", { action: "ai", active: false })
  }
})
