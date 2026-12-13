// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, open, field, save, lookup, button, dialog, fit, colleague } from "./support"
import { tripFixture } from "./trips"
import { finishTrip } from "./haul"
import { fileEvidence } from "./road"

test("match road contract and compare each waiting stop against its allowance", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  const mobile = await colleague(browser, add, "driver")
  try {
    const f = await tripFixture(p, add, manager, mobile)
    await p.goto("/work/road-tariffs")
    await open(p, "登记公路合同价", {
      reference: "BOOK-" + f.id,
      start: day(-2),
      end: day(30),
      "terms-0-code": "WAIT",
      "terms-0-label": "Driver waiting",
      "terms-0-rate": "12.55",
      "terms-0-free": "5",
      "terms-0-step": "10",
      ...fileEvidence,
    })
    await field(dialog(p), "currency").selectOption("GBP")
    await field(dialog(p), "side").selectOption("customer")
    await field(dialog(p), "terms-0-basis").selectOption("wait")
    await lookup(p, "party", f.id)
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待审")
    await manager.goto(p.url())
    await open(manager, "核准费率", fileEvidence)
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await finishTrip(f)
    await p.goto("/work/road-tariffs")
    await open(p, "匹配并测算运价")
    await lookup(p, "run", f.run.heading)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("GBP 25.10")
    await expect(dialog(p).getByRole("table", { name: "场地时间" })).toContainText("19")
    await expect(dialog(p).getByRole("table", { name: "交接凭据" })).toContainText("D" + f.id)
    await fit(p)
  } finally {
    await mobile.close()
    await manager.close()
  }
})
