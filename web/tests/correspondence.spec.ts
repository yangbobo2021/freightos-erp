// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, unique, dialog, fill, open, button, field, fit, save } from "./support"

test("ask for missing air volume, reconcile the replacement list and reprice within the deadline", async ({
  page: p,
  add,
}) => {
  const key = unique(),
    email = "docs-" + key + "@example.org",
    name = "澜辉科技 " + key
  await add("customers", { name, email })
  const price = {
    mode: "air",
    direction: "export",
    origin: "PVG",
    destination: "JFK",
    category: "general",
    equipment: "LOOSE",
    valid_from: day(-1),
    valid_until: day(20),
    basis: "chargeable",
    currency: "USD",
    sell: "5",
  }
  await add("rates", { ...price, carrier: "Silver Cargo", buy: "3.6", transit_days: 2 })
  await add("rates", { ...price, carrier: "Coastal Cargo", buy: "2.2", transit_days: 7 })
  await p.goto("/inbox")
  await button(p, "导入委托").click()
  await button(p, "导入文件").click()
  await fill(dialog(p), {
    subject: "纽约样品补件 " + key,
    sender: email,
    body: "空运出口 PVG → JFK 普货 1 x LOOSE\n品名：纸样",
  })
  await field(dialog(p), "file").setInputFiles([
    { name: "packing.csv", mimeType: "text/csv", buffer: Buffer.from("件数,18\n毛重,300 kg") },
    { name: "shipper.txt", mimeType: "text/plain", buffer: Buffer.from("Shipper: Lumen Paper") },
  ])
  await save(p, "保存")
  await expect(field(p, "packages")).toHaveValue("18")
  const address = p.url()
  const packing = p.locator(".attachment-evidence").filter({ hasText: "packing.csv" })
  await button(packing, "查看").click()
  await expect(packing.locator(".raw-text")).toContainText("毛重,300 kg")
  await button(p.locator(".heading"), "生成方案").click()
  await expect(p.locator(".question-draft")).toContainText("体积")
  await expect(p.locator(".question-draft")).not.toContainText("3.6")
  await open(p, "建立跟进任务")
  await save(p)
  await expect(p.locator(".plan-state")).toHaveText("已执行")
  await p.goto(address)
  await expect(p.locator(".enquiry-thread")).toContainText("补齐委托信息")
  await open(p, "登记补件", { evidence: "客户邮件 " + key, body: "请改用更新后的装箱单。" })
  await field(dialog(p), "file").setInputFiles({
    name: "packing-final.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Packages: 19\nVolume: 1.9 CBM\nGross weight: 300 kg\nArrive by " + day(3)),
  })
  await dialog(p)
    .getByRole("checkbox", { name: /packing.csv/ })
    .check()
  await save(p, "保存补件")
  await expect(packing).toContainText("已被替换")
  await expect(field(p, "deliver_by")).toHaveValue(day(3))
  await expect(field(p, "packages")).toHaveValue("18")
  await button(p, "确认复核").click()
  await expect(p.getByRole("alert")).toContainText("逐项核实")
  await p.locator(".review-conflicts button").filter({ hasText: "packing-final.txt" }).click()
  await p.locator(".suggestions button").filter({ hasText: name }).click()
  await button(p, "确认复核").click()
  await expect(button(p, "创建报价")).toBeEnabled()
  await expect(field(p, "packages")).toHaveValue("19")
  await button(p.locator(".heading"), "生成方案").click()
  await expect(p.locator(".offer-option.excluded")).toContainText("Coastal Cargo")
  await expect(p.locator(".offer-option.picked")).toContainText("Silver Cargo")
  await open(p, "生成待审报价")
  await save(p)
  await p.locator('a[href^="/quotes/"].primary').click()
  await open(p, "批准报价")
  await save(p)
  await expect(button(p, "确认成交并转单")).toBeVisible()
  const quotation = p.url()
  await p.goto(address)
  await open(p, "登记补件", { body: "延后两天出货", evidence: "客户更改出货日" })
  await save(p, "保存补件")
  await expect(p.getByText(/旧报价已暂停使用/)).toBeVisible()
  await p.setViewportSize({ width: 375, height: 800 })
  await fit(p)
  await p.goto(quotation)
  await expect(p.getByText(/这份报价暂停使用/)).toBeVisible()
  await expect(button(p, "确认成交并转单")).toHaveCount(0)
  await expect(button(p, "打印客户报价")).toHaveCount(0)
  await fit(p)
})
