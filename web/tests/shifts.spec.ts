// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, field, save, dialog, fit, colleague, peerAccess, lookup } from "./support"
import { roster } from "./road"

test("accept the assigned duty on mobile, inspect a vehicle and record driving time", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  const mobile = await colleague(browser, add, "driver")
  try {
    const { id, driver, assign } = await roster(add, await peerAccess(manager))
    const account = (await (await mobile.request.get("/api/session/")).json()).user.username
    await p.goto(driver.link)
    await open(p, "绑定司机账号", { evidence: "Matched operator" })
    await lookup(p, "account", account)
    await save(p)
    const shift = await assign()
    await mobile.setViewportSize({ width: 385, height: 840 })
    await mobile.goto("/")
    await expect(mobile.locator(".station-view")).toBeVisible()
    await mobile.locator('a[href="' + shift.link + '"]').click()
    const state = mobile.locator("h1 .badge")
    await expect(state).toHaveText("待确认")
    const clock = Date.now()
    const form = dialog(mobile)
    const action = async (title: string, n: number, values: Record<string, string> = {}) => {
      await open(mobile, title, {
        at: new Date(clock + 60000 * n).toISOString().slice(0, 16),
        evidence: "On site",
        ...values,
      })
      await form.getByLabel("实际时间 · 时区").selectOption("+00:00")
    }
    await action("确认或退回", -160)
    await field(form, "decision").selectOption("accept")
    await save(mobile)
    await expect(state).toHaveText("待出车")
    await action("出车检查", -150, { power: "RG" + id, km: "50000" })
    await field(form, "check_0_0").check()
    await field(form, "check_0_1").check()
    await save(mobile)
    await expect(state).toHaveText("在岗")
    await action("登记作业变化", -50)
    await field(form, "activity").selectOption("drive")
    await field(form, "person").selectOption("driver")
    await save(mobile)
    await action("收车登记", -10, { km: "50030" })
    await save(mobile)
    await expect(state).toHaveText("已收车")
    await fit(mobile)
    await p.goto(shift.link)
    await expect(p.locator("h1 .badge")).toHaveText("已收车")
    await expect(p.locator(".work-stats")).toContainText("40")
  } finally {
    await manager.close()
    await mobile.close()
  }
})
