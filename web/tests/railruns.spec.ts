// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, fill, open, button, dialog, save, colleague, peerAccess, fit } from "./support"
import { railway, schedule, verification } from "./rail"

test("recommend wagons on a train, check segment capacity and trace a timetable change", async ({
  page: p,
  browser,
  add,
}) => {
  const lead = await colleague(browser, add, "manager")
  try {
    const setup = await railway(add, await peerAccess(lead))
    const { id, wagon } = setup
    await wagon("W1")
    await wagon("W2", { payload: 24000 })
    const train = await schedule(add, setup)
    await p.goto(train.link)
    await open(p, "推荐车皮", { "requests-0-position": "1", "requests-0-reserve": "20000" })
    await button(dialog(p), "查看方案").click()
    const pick = dialog(p).getByRole("table", { name: "调车建议" })
    await expect(pick).toContainText("W2" + id)
    await expect(pick).not.toContainText("W1" + id)
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), verification)
    await save(p)
    await expect(p.getByRole("table", { name: "区段使用及余量" })).toContainText("195000")
    await p.setViewportSize({ width: 390, height: 844 })
    await open(p, "班列改点", { minutes: "-15", reference: "NEW" + id, ...verification })
    await save(p)
    await expect(p.getByRole("table", { name: "班列变更" })).toContainText("NEW" + id)
    await fit(p)
    await p
      .getByRole("table", { name: "车皮编排" })
      .getByRole("link", { name: new RegExp("W2" + id) })
      .click()
    await expect(p.getByRole("table", { name: "班列安排" })).toContainText("EX" + id)
    await fit(p)
  } finally {
    await lead.close()
  }
})
