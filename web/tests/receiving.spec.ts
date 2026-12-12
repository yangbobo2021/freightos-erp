// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, open, lookup, field, dialog, save, fit, unique, fill, button, type Add } from "./support"

export async function setupSite(add: Add) {
  const id = unique()
  const owner = await add("customers", { name: "Books " + id })
  const product = await add("work/products/0/new", {
    owner: owner.id,
    sku: id,
    country: "CN",
    name: "Books",
    weight: 1,
    volume: "0.20",
    tracking: "lot",
  })
  const warehouse = await add("work/warehouses/0/new", {
    code: id,
    name: "Main depot",
    place: "CNSHA",
    zone: "Asia/Shanghai",
    address: "East hall 3",
  })
  const contract = await add("work/storage-contracts/0/new", {
    warehouse: warehouse.id,
    owner: owner.id,
    reference: id,
    start: day(-20),
    terms: "Full inspection",
  })
  const bin = async (usage: string, prefix: string, weight = 30) =>
    add("work/bins/0/new", {
      code: prefix + id,
      warehouse: warehouse.id,
      usage,
      zone: "A",
      weight,
      volume: 10,
    })
  const dock = await bin("receive", "R")
  const pick = await bin("pick", "P", 7)
  const reserve = await bin("reserve", "S", 4)
  return { id, owner, product, warehouse, contract, bin, dock, pick, reserve }
}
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
