// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, open, lookup, field, dialog, save, fit, fill, button } from "./support"

import { setupSite } from "./warehouse"
test("receive split quantities and review a two-bin putaway with a warehouse operator", async ({
  page: p,
  add,
}) => {
  const { id, product, contract } = await setupSite(add)
  const asn = await add("work/inbound/0/new", {
    contract: contract.id,
    reference: "ASN-" + id,
    vendor: "Book seller",
    carrier: "Delivery",
    expected: day(-3) + "T11:00:00+08:00",
    until: day() + "T12:00:00+08:00",
    items: [{ product: product.id, quantity: 10, line: "1" }],
    evidence: "Delivery list",
  })
  await p.goto(asn.link)
  const at = (m: number) => day(-1) + "T10:" + m
  await open(p, "核对到仓", { vehicle: "Trailer 72", at: at(10), evidence: "Gate ticket" })
  await save(p)
  await open(p, "登记收货", {
    reference: "G-" + id,
    at: at(20),
    scan: id,
    quantity: "10",
    batch: "Lot-A",
    evidence: "Matched count",
  })
  await lookup(p, "line", id)
  await lookup(p, "bin", "R" + id)
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待质检")
  await open(p, "质检判定", { at: at(30), accepted: "10", evidence: "All units examined" })
  await save(p)
  await open(p, "智能上架")
  await button(dialog(p), "查看方案").click()
  const first = dialog(p).locator(".work-choice").first()
  await expect(first).toContainText("P" + id)
  await expect(first).toContainText("S" + id)
  await button(first, "核对方案").click()
  await expect(field(dialog(p), "places-0-bin")).toHaveValue(new RegExp(id))
  await fill(dialog(p), { at: at(45), evidence: "Two placements" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已完成")
  await expect(p.locator(".work-block").filter({ hasText: "上架决定" })).toContainText("平衡方案")
  await p.goto(asn.link)
  await open(p, "结案核对", { evidence: "Owner accepts count" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已结案")
  await fit(p)
})
