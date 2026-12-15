// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  unique,
  button,
  dialog,
  field,
  fit,
  open,
  save,
  currentRecord,
  fixtureModel,
  fixtureProvider,
} from "./support"

const copy = "空运出口 ICN→SYD 普货 1 x LOOSE\n本票装的是彩色样本。\n毛重：100 kg\n体积：0.8 CBM"

test("Choose an annotated field and keep local measurements without a second provider submission", async ({
  page: p,
  add,
}) => {
  const id = unique()
  const name = "桐海 " + id,
    email = "evidence-" + id + "@example.org"
  await add("customers", { name, email })
  await add("rates", {
    mode: "air",
    direction: "export",
    origin: "ICN",
    destination: "SYD",
    equipment: "LOOSE",
    currency: "USD",
    category: "general",
    basis: "chargeable",
    buy: "2.3",
    sell: "3.5",
    valid_from: day(-1),
    valid_until: day(30),
    transit_days: 3,
    carrier: "Horizon " + id,
  })
  await add("team", { action: "ai", active: true, provider: fixtureProvider })
  try {
    let calls = 0
    p.on("request", (r) => {
      if (r.url().endsWith("/api/studio/read/")) calls++
    })
    await p.setViewportSize({ width: 375, height: 850 })
    await p.goto("/studio")
    const text = field(p, "instruction")
    await text.fill(copy)
    const allow = p.getByRole("checkbox", { name: "允许本次模型解析" })
    await allow.check()
    await text.fill(copy + "\n" + email)
    await expect(allow).not.toBeChecked()
    await allow.check()
    await expect(p.locator(".plan-box")).toContainText("仅发送本次输入")
    await button(p.locator(".plan-box"), "生成方案").click()
    await expect(p).toHaveURL(/\/studio\/\d+$/)
    const evidence = p.locator(".reading-model")
    await expect(evidence).toContainText("与原文取值不同")
    await expect(evidence).toContainText("找到原文片段")
    await expect(evidence).toContainText("第 3 行")
    await expect(evidence).toContainText("找不到原文依据")
    await expect(evidence).not.toContainText("Unsubstantiated value")
    await expect(button(p, "生成待审报价")).toHaveCount(0)
    await fit(p)
    await open(p, "修订并重算")
    await button(dialog(p), "确认").click()
    await expect(dialog(p).getByRole("alert")).toContainText("请先核实模型建议")
    await button(dialog(p).locator(".check-different"), "保留原值").click()
    await button(dialog(p).locator(".check-located"), "采用建议").click()
    await button(dialog(p).locator(".check-uncertain"), "采用建议").click()
    await expect(field(dialog(p), "weight")).toHaveValue("100")
    await expect(field(dialog(p), "goods")).toHaveValue("彩色样本")
    await fit(p)
    await save(p)
    await expect(p.locator(".offer-option.picked")).toContainText("Horizon " + id)
    await expect(evidence).toContainText("人工采纳")
    await open(p, "生成待审报价")
    await save(p)
    await expect(p.locator(".plan-state")).toHaveText("已执行")
    const result = await currentRecord(p, "/briefs/" + p.url().split("/").pop())
    expect(result.brief.model_checks.weight.decision).toEqual("kept")
    expect(result.brief.model_checks.goods.decision).toEqual("accepted")
    expect(result.brief.facts.shipper).toBeUndefined()
    expect(calls).toEqual(1)
  } finally {
    await add("team", { action: "ai", active: false })
  }
})

test("Keep provider advice separate from inbox fields and retry locally after interruption", async ({
  page: p,
  add,
}) => {
  await add("team", { action: "ai", active: true, provider: fixtureProvider })
  try {
    const mail = await add("inbox", { subject: "彩色样本 " + unique(), body: copy })
    await p.goto("/inbox/" + mail.id)
    await button(p, "请求 AI 提取").click()
    await expect(p.locator(".reading-model .check-different")).toContainText("98")
    await expect(field(p, "weight")).toHaveValue("100")
    await expect(field(p, "goods")).toHaveValue("")
    await button(p.locator(".check-located"), "采用建议").click()
    await expect(field(p, "goods")).toHaveValue("彩色样本")
    await expect(p.locator(".check-unsupported button")).toHaveCount(0)
    await button(p, "确认复核").click()
    await expect(button(p, "创建报价")).toBeEnabled()
    let calls = 0
    await p.route("**/api/studio/read/", (route) => {
      calls++
      return route.abort("connectionfailed")
    })
    await p.goto("/studio")
    const source = copy + "\n" + unique()
    await field(p, "instruction").fill(source)
    await p.getByRole("checkbox", { name: "允许本次模型解析" }).check()
    await button(p.locator(".plan-box"), "生成方案").click()
    await expect(button(p, "改用本地解析")).toBeVisible()
    await expect(field(p, "instruction")).toHaveValue(source)
    await button(p, "改用本地解析").click()
    await expect(p).toHaveURL(/\/studio\/\d+$/)
    const row = await currentRecord(p, "/briefs/" + p.url().split("/").pop())
    expect(row.instruction).toEqual(source)
    expect(row.brief.reading).toBeNull()
    expect(row.brief.facts.weight).toEqual("100")
    expect(calls).toEqual(1)
  } finally {
    await add("team", { action: "ai", active: false })
  }
})

test("reconcile one authorized model request from the workbench to the scoped activity record", async ({
  page: p,
  add,
}) => {
  await add("team", { action: "ai", active: true, provider: fixtureProvider })
  try {
    const ref = "Review-" + unique()
    const source = await add("inbox", { subject: ref, body: copy })
    await p.goto("/inbox/" + source.id)
    await button(p, "请求 AI 提取").click()
    await expect(p.locator(".reading-model .check-different")).toContainText("98")
    const calls = await p.request.get("/api/session/")
    const ws = (await calls.json()).workspaces.find((w: { name: string }) => w.name === "澜桥物流验收")
    const response = await p.request.get("/api/audit/?action=model_request", {
      headers: { "X-Workspace": String(ws.id) },
    })
    expect(response.ok()).toBe(true)
    const entries = (await response.json()).results.filter(
      (event: { changes: { source: string; source_id: number } }) =>
        event.changes.source === "enquiry" && event.changes.source_id === source.id,
    )
    expect(entries).toHaveLength(1)
    expect(entries[0].changes.provider).toBe(fixtureProvider)
    expect(entries[0].changes.model).toBe(fixtureModel)
    const call = "AI-" + entries[0].id
    await p.setViewportSize({ width: 375, height: 818 })
    await p.goto("/studio")
    await fit(p)
    await p.getByRole("link", { name: "模型调用", exact: true }).click()
    await expect(p.locator(".mt-kpis")).toContainText("模型响应通过率")
    await fit(p)
    const row = p
      .locator(".mt-records tbody tr")
      .filter({ has: p.getByRole("link", { name: call, exact: true }) })
    await expect(row).toContainText("来件提取")
    await button(row, "核对").click()
    const sheet = dialog(p)
    for (const item of ["委托主题和正文", "响应通过核对", fixtureModel])
      await expect(sheet).toContainText(item)
    for (const content of [
      ref,
      "彩色样本",
      "local-browser-fixture",
      "local-glm-fixture",
      "Unsubstantiated value",
    ])
      await expect(sheet).not.toContainText(content)
    await sheet.getByRole("link", { name: "打开原始单据" }).click()
    await expect(p).toHaveURL(new RegExp("/audit/" + entries[0].id + "$"))
    const main = p.locator("main")
    await expect(main).toContainText(call)
    await expect(main).toContainText("响应通过核对")
    await expect(main).not.toContainText(ref)
    await expect(main).not.toContainText("彩色样本")
    await fit(p)
    await main.getByRole("link", { name: "客户委托 #" + source.id, exact: true }).click()
    await expect(p).toHaveURL(new RegExp("/inbox/" + source.id + "$"))
    await expect(main).toContainText(ref)
  } finally {
    await add("team", { action: "ai", active: false })
  }
})
