// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, open, link, lookup, field, dialog, save, fit, unique, colleague } from "./support"

test("post opening lots with an independent supervisor and follow the owner ledger", async ({
  page: p,
  add,
  browser,
}) => {
  const suffix = unique(),
    code = "DC-" + suffix,
    sku = "BOOK-" + suffix,
    bin = "PAL-" + suffix
  const party = await add("customers", { name: "Reading " + suffix })
  await add("work/products/0/new", {
    owner: party.id,
    sku,
    country: "CN",
    name: "Reference book",
    weight: "1",
    volume: "0.003",
    tracking: "lot",
  })
  await p.goto("/work/warehouses")
  await open(p, "新建仓库", { code, name: "Receiving " + suffix, place: "GBLHR", address: "Bay 3" })
  await field(dialog(p), "zone").selectOption("Europe/London")
  await save(p, "保存")
  await expect(p.locator("h1")).toContainText(code)
  await link(p, "货主与仓储协议").click()
  const ref = "ST-" + suffix
  await open(p, "开通货主", { reference: ref, start: day(-8), terms: "Count on receipt" })
  await lookup(p, "warehouse", code)
  await lookup(p, "owner", party.number)
  await save(p, "保存")
  await link(p, "库区与货位").click()
  await open(p, "新建货位", { code: bin, zone: "A1", weight: "200", volume: "1" })
  await field(dialog(p), "usage").selectOption("reserve")
  await lookup(p, "warehouse", code)
  await save(p, "保存")
  await link(p, "期初库存").click()
  await open(p, "录入期初", {
    reference: "OP-" + suffix,
    at: day(-1) + "T10:00",
    "items-0-batch": suffix,
    "items-0-quantity": "32",
    evidence: "Opening count",
  })
  await lookup(p, "contract", ref)
  await lookup(p, "items-0-product", sku)
  await lookup(p, "items-0-bin", bin)
  await save(p, "保存")
  await expect(p.locator("h1 .badge")).toHaveText("待审")
  const reviewer = await colleague(browser, add, "manager")
  try {
    await reviewer.goto(p.url())
    await open(reviewer, "独立复核", { evidence: "Approved on count" })
    await field(dialog(reviewer), "decision").selectOption("accept")
    await save(reviewer)
    await expect(reviewer.locator("h1 .badge")).toHaveText("已入账")
    await reviewer.locator('a[href^="/work/stock-ledger/"]').first().click()
    await expect(reviewer.locator(".work-block").filter({ hasText: "库存明细账" })).toContainText(sku)
    await reviewer.locator('a[href^="/work/inventory/"]').first().click()
    await expect(reviewer.locator(".work-block").filter({ hasText: "库存身份" })).toContainText(suffix)
    await reviewer.setViewportSize({ width: 390, height: 844 })
    await fit(reviewer)
  } finally {
    await reviewer.close()
  }
})
