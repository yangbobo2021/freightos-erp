// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { ask } from "./rfqSteps"
import { test } from "./analyst"
import { button, dialog, fit, fixtureProvider } from "./support"

const open = "打开客户询价视图。"
async function start(p: Page) {
  await p.goto("/explore")
  await button(p, "打开助手").click()
  await dialog(p)
    .getByRole("button", { name: /切到 AI/ })
    .click()
}

test("navigate from analysis to the request desk and stage on desktop and mobile", async ({
  analyst: p,
  add,
}) => {
  await add("team", { action: "ai", active: true, provider: fixtureProvider })
  try {
    await start(p)
    const first = await ask(p, open)
    expect(first.agent.tool).toBe("open_view")
    expect(first.agent.pending).toBe(0)
    expect(first.agent.goals[0].proposed_view).toBe("rfqs")
    expect(first.interaction.view).toEqual({ destination: "rfqs", route: "/rfqs", kind: "inbox" })
    await expect(p).toHaveURL("/rfqs")
    await expect(p.locator(".rq-desk h1")).toContainText("客户询价")
    await expect(p.locator('.rail [aria-current="page"]')).toContainText("客户询价")
    const panel = dialog(p)
    await expect(panel.locator('[data-view-key="rfqs"]')).toBeVisible()
    await fit(p)
    const files = await ask(p, "打开单票业务视图。")
    expect(files.interaction.view.destination).toBe("shipments")
    await expect(p).toHaveURL("/shipments")
    await expect(p.locator('.rail [aria-current="page"]')).toContainText("单票业务")
    const ambiguous = await ask(p, "打开空运订舱")
    expect(ambiguous.agent.goals[0].reason).toBe("view_choice")
    await expect(p).toHaveURL("/shipments")
    await expect(panel.locator('[data-view-key="report.air"]')).toBeVisible()
    const refresh = p.waitForResponse((r) => r.url().endsWith("/api/views/adjust/"))
    await panel.locator('[data-view-key="work.air-bookings"]').click()
    expect((await refresh).ok()).toBeTruthy()
    await expect(p).toHaveURL("/work/air-bookings")
    await expect(p.locator(".work-board h1")).toContainText("订舱与交接")
    await p.setViewportSize({ width: 375, height: 812 })
    const filtered = await ask(p, "请打开待询运价的客户询价")
    expect(filtered.work.uid).toBe(first.work.uid)
    await expect(p).toHaveURL("/rfqs?stage=source")
    await expect(panel).not.toBeVisible()
    await expect(p.locator(".rq-desk h1")).toBeVisible()
    await expect(p.getByLabel("询价阶段")).toHaveValue("source")
    await fit(p)
    await button(p, "打开助手").click()
    await expect(panel.locator('[data-view-key="rfqs.source"]')).toBeInViewport()
    const next = await ask(p, "切换到委托收件箱")
    expect(next.work.uid).toBe(first.work.uid)
    await expect(p).toHaveURL("/inbox")
    await expect(p.locator("main h1")).toContainText("委托收件箱")
    await expect(panel).not.toBeVisible()
    await fit(p)
    await button(p, "打开助手").click()
    await expect(panel.locator('[data-view-key="inbox"]')).toBeInViewport()
  } finally {
    await add("team", { action: "ai", active: false })
  }
})

test("a late answer leaves manual navigation in place and offers a rechecked destination", async ({
  analyst: p,
  add,
}) => {
  await add("team", { action: "ai", active: true, provider: fixtureProvider })
  try {
    await start(p)
    let resume: () => void
    const wait = new Promise<void>((resolve) => {
      resume = resolve
    })
    await p.route(
      "**/api/assist/",
      async (route) => {
        await wait
        await route.continue()
      },
      { times: 1 },
    )
    const flight = p.waitForRequest((r) => r.url().endsWith("/api/assist/"))
    const pending = ask(p, open)
    await flight
    try {
      await p.locator('.rail a[href="/customers"]').click()
      await expect(p).toHaveURL("/customers")
    } finally {
      resume!()
    }
    const data = await pending
    expect(data.interaction.view.destination).toBe("rfqs")
    const panel = dialog(p)
    await expect(panel).toContainText("保留了当前页面")
    await expect(p).toHaveURL("/customers")
    await panel.locator('[data-view-key="rfqs"]').click()
    await expect(p).toHaveURL("/rfqs")
    await expect(p.locator(".rq-desk h1")).toContainText("客户询价")
  } finally {
    await add("team", { action: "ai", active: false })
  }
})

test("the same name opens from search or a local assistant without widening the view", async ({
  analyst: p,
}) => {
  await p.goto("/")
  await button(p, "全局搜索").click()
  const search = dialog(p)
  await search.getByRole("combobox").fill("> 客户询价")
  await search.locator('[role="option"][href="/rfqs"]').click()
  await expect(p.locator(".rq-desk h1")).toContainText("客户询价")
  await button(p, "打开助手").click()
  const data = await ask(p, "请打开待询运价的客户询价")
  expect(data.mode).toBe("local")
  expect(data.interaction.view.destination).toBe("rfqs.source")
  await expect(p).toHaveURL("/rfqs?stage=source")
  await expect(p.getByLabel("询价阶段")).toHaveValue("source")
})
