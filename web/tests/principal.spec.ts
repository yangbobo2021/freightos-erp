// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, button, field, dialog, open, fill, save, fit, lookup, unique, colleague } from "./support"

test("reconcile funds, agency fees and partial principal payments through two desks", async ({
  page: p,
  add,
  browser,
}) => {
  const key = unique()
  const principal = await add("customers", { name: "Line " + key })
  const peer = await colleague(browser, add, "manager")
  async function review(state: string, title = "复核收支", decision = "accepted") {
    await peer.goto(p.url())
    await open(peer, title, { evidence: "Agreed" })
    await field(dialog(peer), "decision").selectOption(decision)
    await save(peer)
    await expect(peer.locator("h1 .badge")).toHaveText(state)
    await p.reload()
    await expect(p.locator("h1 .badge")).toHaveText(state)
  }
  try {
    await p.goto("/work/agency-accounts")
    await open(p, "新建船代收支", { reference: "DA-" + key, authority: "Mandate" })
    await field(dialog(p), "kind").selectOption("misc")
    await field(dialog(p), "currency").selectOption("USD")
    await lookup(p, "principal", principal.number)
    await save(p, "保存")
    await open(p, "送审预算", {
      "rows-0-key": "F",
      "rows-0-label": "Local agency",
      "rows-0-original": "110",
      requested: "60",
      evidence: "Budget",
    })
    await field(dialog(p), "rows-0-side").selectOption("fee")
    await field(dialog(p), "rows-0-currency").selectOption("USD")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("预算待核")
    await review("归集中")
    for (const [side, value] of [
      ["fee", "107.52"],
      ["advance", "60"],
    ]) {
      await open(p, "登记实际收支", {
        label: "Agency " + side,
        reference: key + "-" + side,
        occurred: day(-1),
        original: value,
        evidence: "Invoice evidence",
      })
      await field(dialog(p), "side").selectOption(side)
      await field(dialog(p), "currency").selectOption("USD")
      await lookup(p, "party", principal.number)
      await save(p)
      await expect(p.locator("main")).toContainText(key + "-" + side)
    }
    await open(p, "核对决算")
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("47.52 USD")
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), { evidence: "Checked by operator" })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("决算待核")
    await review("待委托人确认")
    await open(p, "登记委托方意见", { day: day(), reference: "Agency " + key, evidence: "Reply" })
    await field(dialog(p), "decision").selectOption("approved")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待结算")
    await p.goto("/work/principal-statements")
    await open(p, "按期间核对清算", { start: day(-30), end: day() })
    await field(dialog(p), "currency").selectOption("USD")
    await lookup(p, "principal", principal.number)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("47.52 USD")
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), { due: day(14), evidence: "Approved remit" })
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    await review("待委托人回执", "复核委托人清算", "approved")
    await open(p, "核对清算回执", { confirmed: day(), reference: "OK-" + key, evidence: "Client reply" })
    await field(dialog(p), "decision").selectOption("confirm")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待结算")
    for (const amount of ["40", "7.52"]) {
      await open(p, "登记清算款", {
        paid: day(),
        amount,
        reference: "WIRE-" + key + amount,
        evidence: "Bank statement",
      })
      await field(dialog(p), "direction").selectOption("AR")
      await save(p)
      await expect(p.locator("main")).toContainText("WIRE-" + key + amount)
    }
    await expect(p.locator("h1 .badge")).toHaveText("已结清")
    await p.setViewportSize({ width: 390, height: 850 })
    await fit(p)
  } finally {
    await peer.close()
  }
})
