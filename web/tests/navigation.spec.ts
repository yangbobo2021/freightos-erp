// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { test, link, button, colleague, fit } from "./support"

const rail = (p: Page) => p.locator(".rail")
const desk = { width: 1280, height: 640 }
const phone = { width: 375, height: 812 }

async function selected(p: Page, target: string) {
  const active = rail(p).locator("[aria-current=page]")
  await expect(active).toHaveCount(1)
  await expect(active).toHaveAttribute("href", target)
  await expect(active).toBeInViewport({ ratio: 0.99 })
}

async function primary(p: Page, commercial = true) {
  for (const name of commercial ? ["智能作业台", "业务账单", "经营分析"] : ["智能作业台", "运营分析"])
    await expect(link(rail(p).locator(".nav-set").first(), name)).toBeInViewport({ ratio: 0.99 })
  if (!commercial)
    await expect(
      rail(p).locator("a[href='/bills'], a[href='/charges'], a[href='/analytics']"),
    ).toHaveCount(0)
}

test("Keep bills, analytics and the workbench in reach without exposing money to operations", async ({
  page: p,
  add,
  browser,
}) => {
  await p.setViewportSize(desk)
  await p.goto("/")
  await primary(p)
  await link(rail(p), "智能作业台").click()
  await selected(p, "/studio")
  await expect(p.locator("h1")).toHaveText("智能作业台")
  await link(rail(p), "业务账单").click()
  await selected(p, "/bills")
  await expect(p.locator("h1")).toHaveText("账单管理")
  await link(p, "费用明细").click()
  await selected(p, "/charges")
  await link(p, "账单管理").click()
  await selected(p, "/bills")
  await link(p, "批量制单").click()
  await expect(p).toHaveURL(/\/bill-runs/)
  await selected(p, "/bills")
  await p.locator(".lang").click()
  await expect(link(rail(p), "Bills")).toHaveAttribute("aria-current", "page")
  await expect(link(rail(p), "Charges")).toHaveAttribute("href", "/charges")
  await p.locator(".lang").click()
  await link(rail(p), "经营分析").click()
  await expect(p.locator(".trend")).toBeVisible()
  await selected(p, "/analytics")
  await p.goto("/tasks")
  await selected(p, "/tasks")
  await fit(p)
  const peer = await colleague(browser, add, "ops")
  try {
    await peer.setViewportSize(desk)
    await peer.goto("/")
    await primary(peer, false)
    await link(rail(peer), "运营分析").click()
    await expect(peer.locator(".trend")).toBeVisible()
    await selected(peer, "/performance")
    await peer.setViewportSize(phone)
    await button(peer, "打开菜单").click()
    await primary(peer, false)
    await selected(peer, "/performance")
    await button(peer, "关闭菜单").click()
    await expect(rail(peer)).toBeHidden()
    await fit(peer)
  } finally {
    await peer.close()
  }
})

test("Return keyboard focus after navigating on a phone and release the page on resize", async ({
  page: p,
  add,
}) => {
  expect(add).toBeDefined()
  await p.setViewportSize(phone)
  await p.goto("/")
  const menu = button(p, "打开菜单")
  const dialog = p.getByRole("dialog", { name: "工作区导航" })
  await expect(menu).toHaveAttribute("aria-expanded", "false")
  await expect(rail(p)).toBeHidden()
  await menu.click()
  await expect(dialog).toBeVisible()
  await primary(p)
  await expect(link(dialog, "运营总览")).toBeFocused()
  await link(dialog, "空间设置").focus()
  await p.keyboard.press("Tab")
  await expect(link(dialog, "Portfold")).toBeFocused()
  await p.keyboard.press("Shift+Tab")
  await expect(link(dialog, "空间设置")).toBeFocused()
  await p.keyboard.press("Escape")
  await expect(menu).toBeFocused()
  await menu.click()
  await selected(p, "/")
  await link(dialog, "业务账单").click()
  await expect(p.locator("h1")).toHaveText("账单管理")
  await expect(rail(p)).toBeHidden()
  await fit(p)
  await menu.click()
  await selected(p, "/bills")
  await link(dialog, "经营分析").click()
  await expect(p.locator(".trend")).toBeVisible()
  await fit(p)
  await menu.click()
  await selected(p, "/analytics")
  await p.setViewportSize({ width: 1024, height: 700 })
  await expect(dialog).toHaveCount(0)
  await expect(p.locator(".surface[inert]")).toHaveCount(0)
  await selected(p, "/analytics")
  await link(rail(p), "任务中心").click()
  await p.setViewportSize(phone)
  await menu.click()
  await selected(p, "/tasks")
  await button(p, "关闭菜单").click()
  await expect(menu).toBeFocused()
  await fit(p)
})
