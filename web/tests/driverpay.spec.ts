// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, button, open, save, field, dialog, fit, colleague, peerAccess, link } from "./support"
import { tripFixture } from "./trips"
import { finishTrip } from "./haul"
import { fileEvidence, inMinutes } from "./road"

test("driver sees only released pay advice, contests and checks a partial remittance", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  const driver = await colleague(browser, add, "driver")
  try {
    const f = await tripFixture(p, add, manager, driver)
    const vendor = await add("customers", { name: "Contractor " + f.id })
    const review = await peerAccess(manager)
    const card = await add("work/road-tariffs/0/new", {
      reference: "DR" + f.id,
      side: "driver",
      party: vendor.id,
      fleet: f.fleet.id,
      driver: f.driver.id,
      currency: "GBP",
      start: day(-8),
      end: day(20),
      terms: [{ code: "BASE", label: "Contract fee", basis: "base", rate: "90.50" }],
      ...fileEvidence,
    })
    await review(card.link.slice(1) + "/review", { decision: "accept", ...fileEvidence }, card.version)
    await finishTrip(f)
    await f.respond(
      f.duty.link.slice(1) + "/finish",
      { at: inMinutes(-5), km: 50027, ...fileEvidence },
      (await f.info(f.duty.link)).version,
    )
    const proposal = (await add("work/road-settlements/0/calculate", {
      run: f.run.id,
      selection: "driver",
    })) as unknown as { preview: { options: { values: object }[] } }
    const r = await add("work/road-settlements/0/new", {
      ...proposal.preview.options[0].values,
      ...fileEvidence,
    })
    await review(r.link.slice(1) + "/review", { decision: "accept", ...fileEvidence }, r.version)
    const invoice = "SUP-" + f.id
    await add(
      r.link.slice(1) + "/issue",
      { invoice, due: day(9), ...fileEvidence },
      (await f.info(r.link)).version,
    )
    const username = (await (await driver.request.get("/api/session/")).json()).user.username
    await driver.setViewportSize({ width: 375, height: 810 })
    await driver.goto("/")
    await link(driver, "我的结算").click()
    await expect(driver.locator("h1")).toHaveText("我的结算")
    await expect(driver.locator("main")).not.toContainText(invoice)
    await p.goto(r.link)
    await open(p, "发布给签约司机", { username, ...fileEvidence })
    await save(p)
    await driver.reload()
    await driver.getByRole("link", { name: /^HRA/ }).click()
    await expect(driver.locator("main")).toContainText(invoice)
    await expect(driver.locator("main")).not.toContainText(fileEvidence.evidence)
    await open(driver, "确认收阅", { evidence: "Seen" })
    await save(driver)
    await open(driver, "提出结算异议", { reference: f.id, evidence: "Missing waiting fee" })
    await save(driver)
    await expect(driver.locator("main")).toContainText("处理中")
    await fit(driver)
    await manager.goto(r.link)
    await expect(manager.locator("main")).toContainText("Missing waiting fee")
    await open(manager, "处理账单异议", fileEvidence)
    await field(dialog(manager), "decision").selectOption("uphold")
    await save(manager)
    await manager.locator('.work-block a[href^="/charges/"]').first().click()
    await open(manager, "登记付款", { reference: "BANK-" + f.id, paid_on: day(), amount: "40.10" })
    await save(manager)
    await driver.reload()
    await expect(driver.locator("main")).toContainText("50.40")
    await expect(driver.locator("main")).toContainText("维持原单")
    await fit(driver)
  } finally {
    await driver.close()
    await manager.close()
  }
})
