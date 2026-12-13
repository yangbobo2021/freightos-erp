// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, field, dialog, open, lookup, save, colleague, peerAccess, fit } from "./support"
import { railway, afterHours, verification } from "./rail"

test("validate a lease, review a wagon independently and confirm station custody", async ({
  page: p,
  add,
  browser,
}) => {
  const lead = await colleague(browser, add, "manager")
  try {
    const { id, owner } = await railway(add, await peerAccess(lead))
    await p.goto("/work/rail-wagons")
    await open(p, "登记车皮", {
      authority: id,
      serial: "W" + id,
      model: "Cover 1",
      gauge: "1435",
      tare: "16000",
      payload: "40000",
      volume: "85",
      length: "17.5",
      start: day(-30),
      end: day(90),
      inspection: day(60),
      reference: "L-" + id,
      ...verification,
    })
    await lookup(p, "owner", owner.number)
    for (const [k, v] of Object.entries({ scheme: "local", tenure: "lease", kind: "van" }))
      await field(dialog(p), k).selectOption(v)
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待审")
    await lead.goto(p.url())
    await open(lead, "核准车皮", verification)
    await field(dialog(lead), "decision").selectOption("accept")
    await save(lead)
    await p.reload()
    await p.setViewportSize({ width: 390, height: 850 })
    await open(p, "接管在站车皮", {
      at: afterHours(-8).slice(0, 16),
      reference: "R" + id,
      counterparty: "Station foreman",
      ...verification,
    })
    await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await lookup(p, "station", "A" + id)
    await save(p)
    await expect(p.getByRole("table", { name: "接管轨迹" })).toContainText("Station foreman")
    await fit(p)
    await p
      .locator(".work-facts")
      .getByRole("link", { name: new RegExp("A" + id) })
      .first()
      .click()
    await expect(p.getByRole("table", { name: "在站车皮" })).toContainText("W" + id)
  } finally {
    await lead.close()
  }
})
