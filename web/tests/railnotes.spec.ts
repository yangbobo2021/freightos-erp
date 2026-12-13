// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, button, field, dialog, save, colleague, peerAccess, fit, fill } from "./support"
import {
  railway,
  acceptedOrder,
  wayJob,
  plannedTrain,
  verification,
  afterHours,
  terms,
  routeOrder,
} from "./rail"

test("prepare a scoped rail consignment, verify independently and track the original", async ({
  page: p,
  browser,
  add,
}) => {
  const lead = await colleague(browser, add, "manager")
  try {
    const setup = await railway(add, await peerAccess(lead))
    const { id } = setup
    const train = await plannedTrain(add, setup)
    const order = await routeOrder(add, await acceptedOrder(add, setup, await wayJob(add, setup)), train)
    await p.goto(order.link)
    await open(p, "准备铁路运单")
    await field(dialog(p), "profile").selectOption("cim")
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p).getByRole("table", { name: "车箱清单" })).toContainText("WX" + id)
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), { ...terms(id), clause: "Verified clause C" })
    await field(dialog(p), "medium").selectOption("paper")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待核对")
    await lead.goto(p.url())
    await open(lead, "复核运单", verification)
    await field(dialog(lead), "decision").selectOption("accept")
    await save(lead)
    await p.reload()
    await p.setViewportSize({ width: 390, height: 850 })
    await open(p, "登记签认与正本", {
      at: afterHours(-96).slice(0, 16),
      counterparty: "Rail carrier",
      reference: "R-" + id,
      signature: "Application signed",
      original: "Records office No. A7",
      ...verification,
    })
    await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已签认")
    await expect(p.getByText("Records office No. A7", { exact: true }).first()).toBeVisible()
    await fit(p)
  } finally {
    await lead.close()
  }
})
