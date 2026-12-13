// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, colleague, fit, button } from "./support"
import { startTrip, tripFixture } from "./trips"

test("share a scoped position, stop tracking, and exchange priority dispatch receipts", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  const mobile = await colleague(browser, add, "driver")
  const context = mobile.context()
  try {
    const f = await tripFixture(p, add, manager, mobile)
    await startTrip(f)
    await mobile.setViewportSize({ width: 370, height: 844 })
    await context.grantPermissions(["geolocation"])
    await context.setGeolocation({ latitude: 51.477, longitude: -0.45, accuracy: 7 })
    let sent = 0
    mobile.on("request", (r) => {
      if (
        r.url().includes("/api/field/") &&
        r.method() === "POST" &&
        r.postDataJSON().kind === "position"
      )
        sent++
    })
    await mobile.goto(f.url)
    await button(mobile, "运次通讯").click()
    await expect(button(mobile, "核对一次")).toBeDisabled()
    const panel = mobile.locator(".channel")
    await panel.getByLabel("同意为本站分享位置", { exact: false }).check()
    await button(mobile, "核对一次").click()
    await expect(panel).toContainText("已进入围栏")
    await expect(button(mobile, "登记到场")).toBeVisible()
    await context.setGeolocation({ latitude: 51.49, longitude: -0.35, accuracy: 7 })
    await button(mobile, "前台分享 15 分钟").click()
    await expect(panel).toContainText("围栏外")
    await button(mobile, "停止分享").click()
    await context.setGeolocation({ latitude: 51.47, longitude: -0.4, accuracy: 11 })
    await panel.getByLabel("给对方留言").fill("Please confirm gate 5")
    await panel.getByLabel("优先").check()
    await button(panel, "发送").click()
    await expect(panel.locator("article")).toContainText("Please confirm gate 5")
    await fit(mobile)
    await p.goto("/work/road-runs")
    await p.locator(".waiting").getByRole("link").filter({ hasText: f.run.heading }).click()
    const view = p.locator(".channel")
    await expect(view).toContainText("围栏外")
    await expect(view).toContainText("Please confirm gate 5")
    await button(view, "确认收到").click()
    await expect(button(view, "确认收到")).toHaveCount(0)
    await button(p, "运次通讯").click()
    await view.getByLabel("给对方留言").fill("Gate 5 approved")
    await button(view, "发送").click()
    await expect(view).toContainText("Gate 5 approved")
    await button(mobile, "更新消息").click()
    await expect(panel).toContainText("Gate 5 approved")
    await button(panel, "确认收到").click()
    await expect(button(panel, "确认收到")).toHaveCount(0)
    await expect(panel).toContainText("围栏外")
    expect(sent).toBe(2)
    await fit(mobile)
  } finally {
    await manager.close()
    await mobile.close()
  }
})
