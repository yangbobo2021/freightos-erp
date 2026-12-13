// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  currentRecord,
  open,
  button,
  dialog,
  field,
  save,
  colleague,
  peerAccess,
  fit,
  fill,
  lookup,
} from "./support"
import { activeRail, schedule, afterHours, handoff, verification } from "./rail"

test("recover a missed wagon under a separately confirmed continuation", async ({
  page: p,
  browser,
  add,
}) => {
  const lead = await colleague(browser, add, "manager")
  try {
    const { setup, train, order } = await activeRail(p, add, await peerAccess(lead))
    const continuation = await schedule(add, setup, {
      start: -69,
      service: "REL" + setup.id,
      ref: "R" + setup.id,
    })
    await add(
      train.link.slice(1) + "/activate",
      handoff(-82, "Origin"),
      (await currentRecord(p, train.link)).version,
    )
    await p.goto(train.link)
    await open(p, "登记分离或误接", {
      at: afterHours(-81).slice(0, 16),
      expected: afterHours(-78).slice(0, 16),
      reference: "MISSED",
      counterparty: "Carrier",
      place: "Door 2",
      circumstances: "Missed the connection",
      ...verification,
    })
    await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await dialog(p).getByLabel("预计恢复或可接续时间 · 时区").selectOption("+00:00")
    await field(dialog(p), "kind").selectOption("miss")
    await lookup(p, "slots-0-slot", "WX" + setup.id)
    await save(p)
    await expect(p.getByRole("table", { name: /影响估计/ })).toContainText(order.number)
    await lead.setViewportSize({ width: 390, height: 850 })
    await lead.goto(p.url())
    await open(lead, "比较接续班列")
    await button(dialog(lead), "查看方案").click()
    await expect(dialog(lead).getByRole("table", { name: "继续使用原车" })).toContainText(
      "WX" + setup.id,
    )
    await expect(dialog(lead).getByRole("table", { name: "替代班列" })).toContainText(
      continuation.number,
    )
    await button(dialog(lead), "核对方案").click()
    await fill(dialog(lead), {
      at: afterHours(-75).slice(0, 16),
      reference: "ALT",
      counterparty: "Station office",
      authority: "Addendum",
      ...verification,
    })
    await dialog(lead).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await save(lead)
    await expect(lead.locator("h1 .badge")).toHaveText("已改配")
    await fit(lead)
    await lead.goto(order.link)
    await expect(lead.getByRole("table", { name: "承运安排" })).toContainText(continuation.number)
    await expect(lead.getByRole("table", { name: "铁路异常与改配" })).toContainText(train.number)
  } finally {
    await lead.close()
  }
})
