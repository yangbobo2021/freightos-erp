// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, open, link, lookup, field, button, save, dialog, fill, fit, unique } from "./support"

test("confirm a purchase order with both parties and allocate ready goods to a new shipment", async ({
  page: p,
  add,
}) => {
  const ref = "SUP-" + unique()
  const buyer = await add("customers", { name: "Bright " + ref })
  const seller = await add("customers", { name: "Rope " + ref })
  const sku = "LIGHT-" + unique()
  await p.goto("/work")
  await p.locator(".work-catalog a").filter({ hasText: "商品目录" }).click()
  await open(p, "新建商品")
  await lookup(p, "owner", buyer.number)
  await fill(dialog(p), { sku, name: "Lamp", weight: "2", volume: "0.05", multiple: "10" })
  await field(dialog(p), "country").selectOption("CN")
  await save(p, "保存")
  await expect(p.locator("h1")).toContainText(sku)
  await link(p, "采购与销售订单").click()
  await open(p, "新建订单")
  await lookup(p, "buyer", buyer.number)
  await lookup(p, "seller", seller.number)
  await lookup(p, "items-0-product", sku)
  await fill(dialog(p), {
    reference: ref,
    origin: "CNSHA",
    destination: "DEHAM",
    placed: day(-5),
    ready: day(),
    due: day(40),
    "items-0-line": "001",
    "items-0-quantity": "100",
    "items-0-price": "10.5",
    evidence: "PO signed",
  })
  await field(dialog(p), "incoterm").selectOption("FCA")
  await save(p, "保存")
  await expect(p.locator("h1 .badge")).toHaveText("待确认")
  for (const side of ["buyer", "seller"]) {
    await open(p, "登记供需回执", { evidence: side + "-accepted" })
    await field(dialog(p), "party").selectOption(side)
    await field(dialog(p), "decision").selectOption("accepted")
    await save(p)
    await expect(p.locator(".work-block").filter({ hasText: "订单修订" })).toContainText(
      side + "-accepted",
    )
  }
  await expect(p.locator("h1 .badge")).toHaveText("已生效")
  const at = day(-1) + "T20:00"
  for (const phase of ["produced", "ready", "handed"]) {
    await open(p, "登记生产交接", { at, quantity: "90", reference: phase + " confirmed" })
    await field(dialog(p), "phase").selectOption(phase)
    await field(dialog(p), "line").selectOption({ index: 1 })
    await save(p)
    await expect(p.locator(".work-block").filter({ hasText: "生产交接" })).toContainText(
      phase + " confirmed",
    )
  }
  await open(p, "规划发运", { max_weight: "160", max_volume: "4", planned: day() })
  await field(dialog(p), "equipment").selectOption("LCL")
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText("160 kg")
  await button(dialog(p), "核对方案").click()
  await expect(field(dialog(p), "items-0-quantity")).toHaveValue("80")
  await fill(dialog(p), { evidence: "Confirmed" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待实装")
  await open(p, "核对实装", { at: day(-1) + "T21:30", evidence: "Loader 81" })
  await expect(field(dialog(p), "items-0-packages")).toHaveValue("8")
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已实装")
  await p.locator(".work-facts").getByRole("link", { name: /^S\d+/ }).click()
  await expect(p.locator(".job-head")).toContainText("海运")
  await expect(p.locator(".job-tabs")).toContainText("货物明细 · 1")
  await fit(p)
})
