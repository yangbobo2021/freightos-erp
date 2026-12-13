// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, button, dialog, save, colleague, peerAccess, fit, fill } from "./support"
import { railway, acceptedOrder, wayJob, plannedTrain, verification } from "./rail"

test("inspect a rail route with limited history, reserve it and release all sectors", async ({
  page: p,
  browser,
  add,
}) => {
  const lead = await colleague(browser, add, "manager")
  try {
    const setup = await railway(add, await peerAccess(lead))
    const { id } = setup
    const train = await plannedTrain(add, setup)
    const order = await acceptedOrder(add, setup, await wayJob(add, setup))
    await p.setViewportSize({ width: 390, height: 850 })
    await p.goto(order.link)
    await open(p, "联算路径与配载")
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p).getByRole("table", { name: "衔接与余量" })).toContainText("样本不足")
    await expect(dialog(p).getByRole("table", { name: "逐段配载" })).toContainText("WX" + id)
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), verification)
    await save(p)
    await fit(p)
    await p
      .getByRole("table", { name: "承运安排" })
      .getByRole("link", { name: new RegExp("EX" + id) })
      .click()
    await expect(p).toHaveURL(new RegExp(train.link + "$"))
    await p.getByRole("table", { name: "班列货载" }).getByRole("link", { name: order.number }).click()
    await open(p, "撤回铁路配载", verification)
    await save(p)
    await expect(p.getByRole("table", { name: "决策历史" })).toContainText("撤回")
    await expect(p.locator("h1 .badge")).toHaveText("已受理")
  } finally {
    await lead.close()
  }
})
