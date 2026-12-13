// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  open,
  field,
  save,
  lookup,
  button,
  dialog,
  fit,
  colleague,
  peerAccess,
  fill,
} from "./support"
import { tripFixture } from "./trips"
import { finishTrip } from "./haul"
import { fileEvidence } from "./road"

test("settle a delivered trip with tolls and hold the balance on a disputed receipt", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  const driver = await colleague(browser, add, "driver")
  try {
    const f = await tripFixture(p, add, manager, driver)
    const review = await peerAccess(manager)
    const rate = await add("work/road-tariffs/0/new", {
      reference: f.id,
      side: "customer",
      party: f.customer.id,
      currency: "GBP",
      start: day(-8),
      end: day(20),
      terms: [{ code: "BASE", label: "Trip fee", basis: "base", rate: "80" }],
      ...fileEvidence,
    })
    await review(rate.link.slice(1) + "/review", { decision: "accept", ...fileEvidence }, rate.version)
    await finishTrip(f)
    await p.goto("/work/road-settlements")
    await open(p, "测算公路结算")
    await lookup(p, "run", f.run.heading)
    await button(dialog(p), "添加行").click()
    await field(dialog(p), "extras-0-kind").selectOption("toll")
    await fill(dialog(p), {
      "extras-0-issuer": "River",
      "extras-0-reference": "TOLL-" + f.id,
      "extras-0-amount": "2.15",
      "extras-0-evidence": "Bridge receipt",
    })
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("GBP 82.15")
    await expect(dialog(p)).toContainText("D" + f.id)
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), fileEvidence)
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    const bill = p.url()
    await manager.goto(bill)
    await open(manager, "复核公路结算", fileEvidence)
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await p.reload()
    await open(p, "登记公路账单", { invoice: "AR-" + f.id, due: day(10), ...fileEvidence })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已开账")
    const visit = () => p.locator('.work-block a[href^="/charges/"]').first().click()
    await visit()
    await open(p, "登记收款", { reference: "RC-" + f.id, paid_on: day(), amount: "22.50" })
    await save(p)
    await expect(p.locator("main")).toContainText("59.65")
    await p.getByRole("link", { name: /来源单据/ }).click()
    await expect(p).toHaveURL(bill)
    await p.setViewportSize({ width: 390, height: 830 })
    await open(p, "提出账单异议", { reference: "D-" + f.id, ...fileEvidence })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("异议中")
    await fit(p)
    await visit()
    await expect(p.locator("main")).toContainText("59.65")
    await expect(button(p, "登记收款")).toHaveCount(0)
    await manager.reload()
    await open(manager, "处理账单异议", fileEvidence)
    await field(dialog(manager), "decision").selectOption("uphold")
    await save(manager)
    await p.reload()
    await expect(button(p, "登记收款")).toBeVisible()
  } finally {
    await driver.close()
    await manager.close()
  }
})
