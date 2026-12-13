// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, link, dialog, field, fill, save, unique, fit, open } from "./support"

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

test("Resolve invalid airport details in the selected language before saving the flight", async ({
  page: p,
  add,
}) => {
  expect(add).toBeDefined()
  await p.goto("/work/flights")
  await p.locator(".lang").click()
  const code = "TB" + (10000 + parseInt(unique().slice(0, 4), 16))
  await open(p, "Add flight", {
    code,
    carrier: "星港 " + unique(),
    aircraft: "B777",
    origin: "PVG",
    destination: "PVG",
    cutoff: "2027-08-14T06:00",
    depart: "2027-08-14T10:00",
    arrive: "2027-08-14T13:45",
    pieces: "110",
    weight: "290",
    volume: "7",
    reference: "Space confirmation " + code,
  })
  const form = dialog(p)
  await expect(form.locator(".work-time-box").last()).toContainText("UTC+08:00")
  await button(form, "Save").click()
  await expect(form.getByRole("alert")).toContainText("Departure and arrival airports must differ.")
  await expect(field(form, "carrier")).toHaveValue(/^星港 /)
  let release!: () => void
  const waiting = new Promise<void>((resolve) => {
    release = resolve
  })
  await p.route(/\/api\/airports\/\?.*exact=NRT/, async (route) => {
    await waiting
    await route.continue()
  })
  await fill(form, { destination: "NRT" })
  try {
    await expect(button(form, "Checking airport times")).toBeDisabled()
    await expect(button(form, "Cancel")).toBeEnabled()
  } finally {
    release()
  }
  await expect(form.locator(".work-time-box").last()).toContainText("Asia/Tokyo · UTC+09:00")
  await save(p, "Save")
  await expect(p.locator("h1")).toContainText(code)
  await expect(p.locator(".work-facts")).toContainText("13:45 +0900")
  await fit(p)
})
