// SPDX-FileCopyrightText: 2026 yangbobo2021
import { day } from "../src/labels"
import { unique, type Add } from "./support"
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
