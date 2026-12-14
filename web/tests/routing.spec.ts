// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, dialog, button, field, open, save, lookup, fit, colleague, peerAccess } from "./support"
import { inMinutes, routing } from "./road"

test("compare duty routes inspect live stop data reserve and release a run", async ({
  page: p,
  browser,
  add,
}) => {
  const manager = await colleague(browser, add, "manager")
  try {
    const { id, duty } = await routing(add, await peerAccess(manager))
    await p.goto("/work/route-plans")
    await open(p, "比较配车方案")
    await lookup(p, "matrix", "MX" + id)
    await lookup(p, "orders-0-order", "BK" + id)
    await lookup(p, "teams-0-shift", duty.number)
    await lookup(p, "teams-0-origin", "A" + id)
    await lookup(p, "teams-0-destination", "A" + id)
    // Leave time for the user to inspect stops, including across a five-minute boundary.
    const depart = field(dialog(p), "teams-0-depart")
    await depart.locator("..").locator("select").selectOption("+00:00")
    await depart.fill(inMinutes(15).slice(0, 16))
    await field(dialog(p), "teams-0-per_km").fill("1.5")
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("GBP 35.00")
    const map = dialog(p).getByRole("region", { name: /站点示意/ })
    await expect(map.getByRole("img")).toBeVisible()
    await map.getByRole("button", { name: /提货/ }).click()
    await expect(map).toContainText("320 kg")
    await button(dialog(p), "核对方案").click()
    await field(dialog(p), "evidence").fill("Supervisor checked road access")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已预留")
    await p.setViewportSize({ width: 390, height: 830 })
    await expect(p.getByRole("region", { name: /站点示意/ })).toBeVisible()
    await fit(p)
    await p.getByRole("table", { name: "出车安排" }).getByRole("link").first().click()
    await expect(p.locator("h1 .badge")).toHaveText("待派发")
    await open(p, "撤回运次", { evidence: "Revise plan" })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已撤回")
    await fit(p)
  } finally {
    await manager.close()
  }
})
