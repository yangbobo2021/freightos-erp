// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, button, dialog, link, fit, unique, colleague, type Add } from "./support"

async function route(add: Add) {
  const name = "Horizon " + unique()
  const client = await add("customers", { name })
  const job = await add("shipments", {
    customer: client.id,
    mode: "air",
    origin: "CNPVG",
    destination: "USLAX",
    equipment: "LOOSE",
    quantity: 1,
    weight: "32.640",
    packages: 3,
  })
  return { client, job, name }
}

test("Find a measure using English words in Chinese and reuse only compatible report filters", async ({
  add,
  browser,
}) => {
  const { client, job, name } = await route(add)
  const p = await colleague(browser, add, "manager")
  try {
    await p.setViewportSize({ width: 340, height: 708 })
    await p.goto("/shipments")
    await button(p, "打开助手").click()
    const chat = dialog(p),
      box = chat.getByLabel("业务问题")
    await box.fill("本月客户“" + name + "”的空运票量")
    await box.press("Enter")
    await expect(chat.locator(".answer-basis")).toHaveCount(1)
    const open = button(chat, "查找指标"),
      search = chat.getByLabel("搜索指标")
    await box.fill("留在输入框的问题")
    await open.click()
    await expect(search).toBeFocused()
    await search.fill("该指标尚不支持")
    await expect(chat).toContainText("该范围未找到指标")
    await button(chat, "查看全部报表").click()
    await button(chat, "返回提问").click()
    await expect(open).toBeFocused()
    await expect(box).toHaveValue("留在输入框的问题")
    await open.click()
    await search.fill("on time departures")
    await chat.locator(".catalog-row").filter({ hasText: "批次起飞准点率" }).click()
    await expect(chat.getByRole("alert")).toContainText("上次有不适用的条件")
    await expect(button(chat, "查询指标")).toBeDisabled()
    await chat.getByRole("checkbox").uncheck()
    await expect(button(chat, "查询指标")).toBeEnabled()
    await button(chat, "返回指标列表").click()
    await chat.getByLabel("筛选报表").selectOption("volume")
    await search.fill("gross weight")
    await chat.locator(".catalog-row").filter({ hasText: "毛重" }).click()
    await expect(chat.getByRole("checkbox")).toBeChecked()
    await expect(chat.getByLabel("统计期间")).toHaveValue("keep")
    await chat.getByLabel("分组方式").selectOption("to_country")
    await chat.getByLabel("统计期间").selectOption("range")
    await chat.getByLabel("开始日期").fill(day(-2))
    await chat.getByLabel("截止日期").fill(day(1))
    await fit(p)
    expect(
      await chat.locator(".measure-catalog").evaluate((e) => e.scrollWidth - e.clientWidth),
    ).toBeLessThanOrEqual(1)
    const post = p.waitForRequest((req) => req.url().endsWith("/api/assist/") && req.method() === "POST")
    await button(chat, "查询指标").click()
    const body = (await post).postDataJSON()
    expect(body.purpose).toBe("metric")
    expect(body.mode).toBe("local")
    expect(body.context).toBeTruthy()
    expect(body.question).toBeUndefined()
    await expect(chat.locator(".answer-basis")).toHaveCount(2)
    await expect(chat.locator(".prose").last()).toContainText("32.640kg")
    await expect(box).toHaveValue("留在输入框的问题")
    await button(chat, "查看来源").click()
    await expect(chat.locator("details[open] a")).toContainText(job.number)
    const proof = chat.locator(".answer-basis").last()
    const url = new URL((await link(proof, "打开报表").getAttribute("href"))!, p.url())
    expect(Object.fromEntries(url.searchParams)).toMatchObject({
      report: "volume",
      metric: "kg",
      by: "created",
      f_customer: String(client.id),
      f_mode: "air",
      group: "to_country",
      from_on: day(-2),
      through: day(1),
    })
    const digest = await proof.locator("code").innerText()
    await link(proof, "打开报表").click()
    await expect(p.locator("main")).toContainText(digest)
  } finally {
    await p.close()
  }
})

test("Switch from an individual shipment to office metrics without carrying private job scope", async ({
  add,
  browser,
}) => {
  const { job } = await route(add)
  const p = await colleague(browser, add, "ops")
  try {
    await p.goto("/shipments/" + job.id)
    await button(p, "个人菜单").click()
    await button(p, "English").click()
    await button(p, "Ask about job").click()
    const chat = dialog(p)
    await button(chat, "Find a measure").click()
    await expect(chat.locator(".catalog-row").first()).toBeVisible()
    await expect(chat.locator(".measure-catalog")).not.toContainText("Job profitability")
    await expect(chat.locator(".measure-catalog")).not.toContainText("Billing and settlement activity")
    await chat.getByLabel("Search measures").fill("起飞准点率")
    await chat.locator(".catalog-row").filter({ hasText: "On-time departures" }).click()
    await expect(chat).toContainText("The office query excludes the current record filter")
    await expect(chat.locator(".catalog-scope")).toContainText(job.number)
    await expect(chat.getByRole("checkbox")).toHaveCount(0)
    await chat.getByLabel("Group by").selectOption("aircraft")
    const post = p.waitForRequest((req) => req.url().endsWith("/api/assist/") && req.method() === "POST")
    await button(chat, "Run query").click()
    const body = (await post).postDataJSON()
    expect(body.shipment).toBeUndefined()
    expect(body.context).toBeUndefined()
    await expect(chat.locator(".answer-basis")).toContainText("On-time departures")
    await expect(chat.locator(".prose").last()).toContainText("Insufficient data")
    await button(chat, "Show sources").click()
    await expect(chat.locator(".answer-basis")).toHaveCount(2)
    const href = await link(chat.locator(".answer-basis").last(), "Open report").getAttribute("href")
    expect(href).toContain("/performance?")
    expect(href).toContain("metric=dep_ontime")
    expect(href).toContain("group=aircraft")
    await fit(p)
  } finally {
    await p.close()
  }
})
