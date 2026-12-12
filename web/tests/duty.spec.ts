// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  button,
  colleague,
  dialog,
  field,
  fill,
  fit,
  lookup,
  open,
  peerAccess,
  save,
  test,
  unique,
} from "./support"
import { approvedDeclaration } from "./customs"

test("allocate a foreign freight expense to item value and duty", async ({ page: p, browser, add }) => {
  const key = unique()
  const manager = await colleague(browser, add, "manager")
  const review = await peerAccess(manager)
  try {
    const { entry, job } = await approvedDeclaration(add, review, key)
    const fx = await add("work/exchange-rates/0/new", {
      series: key,
      edition: "Training",
      kind: "customs",
      base: "GBP",
      jurisdiction: "GB",
      source: "Test",
      start: day(-1),
      end: day(1),
      rows: [{ currency: "USD", rate: "1.25" }],
      evidence: "Example",
    })
    const ok = { decision: "accept", evidence: "Reviewed" }
    await review(fx.link.slice(1) + "/review", ok, fx.version)
    await p.goto("/work/duty-plans")
    await open(p, "建立税费方案", {
      code: key,
      edition: "One",
      name: "Policy " + key,
      start: day(-1),
      end: day(2),
      source: "Example",
      "measures-0-key": "T1",
      "measures-0-order": "1",
      "measures-0-prefix": "*",
      "measures-0-percent": "10",
      "measures-0-basis": "Training",
      evidence: "Verified",
    })
    for (const [k, v] of Object.entries({
      jurisdiction: "GB",
      flow: "import",
      currency: "GBP",
      "measures-0-kind": "duty",
    }))
      await field(dialog(p), k).selectOption(v)
    await save(p, "保存")
    await manager.goto(p.url())
    await open(manager, "复核方案", { evidence: "Authorized" })
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText("在用")
    await p.goto("/work/valuations")
    await open(p, "逐项估算")
    await lookup(p, "entry", entry.number)
    await lookup(p, "plan", key)
    await lookup(p, "exchange", fx.number)
    await button(dialog(p), "添加行").click()
    await fill(dialog(p), {
      "costs-0-reference": "FT-21",
      "costs-0-amount": "12.50",
      "costs-0-reason": "Freight",
    })
    await field(dialog(p), "costs-0-scope").selectOption("both")
    await field(dialog(p), "costs-0-currency").selectOption("USD")
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("38.50")
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), { evidence: "Reconciled" })
    await save(p, "保存")
    await manager.goto(p.url())
    await open(manager, "复核到岸成本", { evidence: "Original reviewed" })
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText("在用")
    await expect(manager.locator("main")).toContainText("3.50")
    const original = await add("documents", {
      shipment: job.id,
      kind: "other",
      filename: "Official-" + key,
      text: "item,tax,amount,credit\n1,T1,4.00,0.00",
    })
    await add(
      "documents/" + original.id + "/review",
      { fields: {}, note: "Original checked" },
      original.version,
    )
    await p.goto("/work/duty-notices")
    await open(p, "对照税单")
    await lookup(p, "run", entry.number)
    await lookup(p, "document", original.number)
    await button(dialog(p), "查看方案").click()
    await button(dialog(p), "核对方案").click()
    await expect(field(dialog(p), "items-0-amount")).toHaveValue("4.00")
    await fill(dialog(p), {
      authority: "Authority",
      reference: "ASSESS-" + key,
      entry_ref: "L-" + key,
      issued: day(),
      due: day(4),
      total: "4.00",
      variance: "Assessment adjustment",
      evidence: "Reviewed originals",
    })
    await field(dialog(p), "method").selectOption("advance")
    await save(p, "保存")
    await manager.goto(p.url())
    await open(manager, "独立复核税单", { evidence: "Amount checked" })
    await field(dialog(manager), "decision").selectOption("accept")
    await field(dialog(manager), "changes").check()
    await save(manager)
    await open(manager, "办理收付", { invoice: "AR-" + key, recover_by: day(4), evidence: "Authority" })
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText("已办理")
    await expect(manager.locator("main")).toContainText("垫付净额")
    await expect(manager.locator("main")).toContainText("39.00")
    await manager.setViewportSize({ width: 375, height: 810 })
    await fit(manager)
  } finally {
    await manager.close()
  }
})
