// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { readFileSync } from "node:fs"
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

test("localize an air import, hand off the frozen package and separate two release outcomes", async ({
  page: p,
  add,
  browser,
}) => {
  const key = unique()
  const manager = await colleague(browser, add, "manager")
  async function check(title: string, outcome: string) {
    await manager.goto(p.url())
    await open(manager, title, { evidence: "Checked independently" })
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText(outcome)
    await p.reload()
  }
  try {
    const { entry } = await approvedDeclaration(add, await peerAccess(manager), key)
    await p.goto("/work/border-profiles")
    await open(p, "按地区起草")
    for (const [name, value] of Object.entries({ jurisdiction: "GB", flow: "import", mode: "air" }))
      await field(dialog(p), name).selectOption(value)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("HMRC")
    await button(dialog(p), "核对方案").first().click()
    await fill(dialog(p), {
      code: key,
      edition: "1",
      recipient: "Filing firm " + key,
      valid_from: day(-1),
      valid_until: day(1),
      evidence: "Local procedure",
    })
    await save(p, "保存")
    await check("复核启用", "在用")
    await p.goto("/work/filings")
    await open(p, "匹配地区规则")
    await lookup(p, "entry", entry.number)
    await button(dialog(p), "查看方案").click()
    await dialog(p)
      .getByText(key + " · 1", { exact: true })
      .first()
      .waitFor()
    await button(dialog(p), "核对方案").first().click()
    await fill(dialog(p), { evidence: "Agency mandate" })
    await save(p, "保存")
    await open(p, "预填地区资料")
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText(entry.number)
    await button(dialog(p), "核对方案").click()
    await expect(field(dialog(p), "v_PARTY")).toHaveValue(key)
    await fill(dialog(p), {
      v_DECL: "IM",
      v_ADDITIONAL: "A",
      v_LOCATION: "TEST",
      "goods-0-v_EXTRA": "AAA",
      "goods-0-v_DOCS": "N935",
      evidence: "Documents checked",
    })
    await save(p)
    await check("复核交接", "待递交")
    const download = p.waitForEvent("download", { timeout: 8000 })
    await button(p, "代理交接包").click()
    expect(readFileSync(await (await download).path()).toString("latin1")).toContain("manifest.json")
    await open(p, "登记已实际递交", { message_id: "RECEIPT-" + key, evidence: "Confirmed hand-off" })
    await save(p)
    for (const [kind, expected] of [
      ["released", "已放行"],
      ["cleared", "已清关"],
    ]) {
      await open(p, "登记外部回执", {
        authority_ref: "TEST-" + key,
        message_id: kind + key,
        evidence: "Authority record",
      })
      await field(dialog(p), "kind").selectOption(kind)
      await save(p)
      await expect(p.locator("main")).toContainText("待核实决定")
      await check("复核回执", expected)
    }
    await p.setViewportSize({ width: 390, height: 844 })
    await expect(p.locator("h1 .badge")).toHaveText("已清关")
    await fit(p)
  } finally {
    await manager.close()
  }
})
