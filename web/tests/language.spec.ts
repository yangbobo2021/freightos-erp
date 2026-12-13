// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, link, dialog, field, fill, save, unique, fit } from "./support"

test("Follow office language, override it on one device and keep client access independent", async ({
  page: p,
  add,
}) => {
  expect(add).toBeDefined()
  const suffix = unique(),
    name = "Transit Dublin " + suffix
  const workspace = p.locator(".workspace-button")
  const choose = async (target: string) => {
    await workspace.click()
    await button(p.locator(".popover"), target).click()
    await expect(workspace).toHaveText(target)
  }
  await p.goto("/settings")
  await expect(workspace).toBeVisible()
  const home = await workspace.innerText()
  await button(p, "新增公司").click()
  await fill(dialog(p), { name, code: "IE" + suffix })
  await field(dialog(p), "country").selectOption("IE")
  await field(dialog(p), "language").selectOption("en")
  await save(p, "保存")
  await expect(p.getByRole("row").filter({ hasText: name })).toBeVisible()
  await choose(name)
  await expect(p.locator("html")).toHaveAttribute("lang", "en")
  await link(p, "Settings").click()
  await expect(p.locator(".subtitle")).toContainText("Europe/Dublin")
  await expect(p.locator("h1")).toHaveText("Team & settings")
  await p.locator(".lang").click()
  await expect(p.locator("h1")).toHaveText("团队与设置")
  await p.reload()
  await expect(button(p, "恢复机构默认语言")).toBeVisible()
  await choose(home.trim())
  await expect(p.locator("html")).toHaveAttribute("lang", "zh-CN")
  await p.locator(".lang").click()
  await expect(p.locator("html")).toHaveAttribute("lang", "en")
  await choose(name)
  await link(p, "空间设置").click()
  await button(p, "恢复机构默认语言").click()
  await expect(p.locator("h1")).toHaveText("Team & settings")
  await p.goto("/client/")
  await expect(p.locator(".portal-wait")).toContainText("当前账号没有可用的客户授权")
  await link(p, "员工工作台").click()
  await expect(p.locator("html")).toHaveAttribute("lang", "en")
  await expect(workspace).toHaveText(name)
  await link(p, "Settings").click()
  await p.setViewportSize({ width: 375, height: 800 })
  await fit(p)
})
