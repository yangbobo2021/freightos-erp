// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, unique, button, field, open, save, link, fill, fit, dialog } from "./support"

const source = [
  "货物清单",
  "Goods,Packages,Gross weight per carton (kg),Net kg,Length (cm),Width (mm),Height (m),Marks,Country,Package type,Unit",
  "Cotton,3,20,45,30,500,1,A,CN,BOX,1",
  "Fabric,2,20,30,30,500,1,B,,,",
  "Grand total,5,100,75,,,,,,,",
].join("\n")

test("review row totals through air pricing and import only the checked cargo", async ({
  page: p,
  add,
}) => {
  const key = unique(),
    name = "启运纺织 " + key,
    email = "packing-" + key + "@example.org"
  await add("customers", { name, email })
  await add("rates", {
    origin: "PVG",
    destination: "AMS",
    direction: "export",
    mode: "air",
    equipment: "LOOSE",
    category: "general",
    carrier: "Nova " + key,
    basis: "chargeable",
    buy: "3.2",
    sell: "4.1",
    currency: "EUR",
    transit_days: 2,
    valid_from: day(-1),
    valid_until: day(10),
  })
  await p.goto("/inbox")
  await button(p, "导入委托").click()
  await open(p, "导入文件", {
    subject: "Packing " + key,
    sender: email,
    body: "空运出口 PVG → AMS 普货 1 x LOOSE\n品名：布料",
  })
  await field(dialog(p), "file").setInputFiles({
    name: "packing-" + key + ".csv",
    mimeType: "text/csv",
    buffer: Buffer.from(source),
  })
  await save(p, "保存")
  const sheet = p.locator(".ls-sheet")
  await expect(sheet).toContainText("2 行明细")
  await expect(sheet.locator(".ls-summary")).toContainText("0.750")
  await expect(field(p, "packages")).toHaveValue("5")
  await expect(field(p, "weight")).toHaveValue("100.000")
  await button(sheet, "对照原值").click()
  await expect(sheet.locator(".ls-orig").first()).toContainText("500")
  await expect(sheet.locator(".ls-orig").first()).toContainText("每件")
  await p.setViewportSize({ width: 375, height: 812 })
  await fit(p)
  await p.setViewportSize({ width: 1370, height: 900 })
  await p.locator(".suggestions button").filter({ hasText: name }).click()
  await button(p, "确认复核").click()
  await expect(p.getByRole("alert")).toContainText("请先勾选")
  await field(p, "weight").fill("99")
  await expect(field(p, "note")).toHaveAttribute("required", "")
  await button(sheet, "填入验算合计").click()
  await expect(field(p, "weight")).toHaveValue("100.000")
  await sheet.getByRole("checkbox").check()
  await button(p, "确认复核").click()
  await expect(button(p, "创建报价")).toBeEnabled()
  await button(p.locator(".heading"), "生成方案").click()
  await expect(p.locator(".evidence-fields")).toContainText("装箱验算")
  await expect(p.locator(".evidence-fields")).toContainText("CSV · 3–4")
  await expect(p.locator(".offer-option.picked")).toContainText("Nova " + key)
  await open(p, "生成待审报价")
  await save(p)
  await p.locator('a[href^="/quotes/"].primary').click()
  await open(p, "批准报价")
  await save(p)
  await open(p, "确认成交并转单", { evidence: "Client approval" })
  await save(p)
  await p.locator(".job-tabs button").filter({ hasText: "单证" }).click()
  await link(p, "packing-" + key + ".csv").click()
  await expect(button(sheet, "转入货物明细")).toHaveCount(0)
  await sheet.getByRole("checkbox").check()
  await button(p, "确认复核").click()
  await expect(button(sheet, "转入货物明细")).toBeVisible()
  await open(p, "转入货物明细", {
    "all.country": "CN",
    "all.package_type": "CTN",
    evidence: "核对原件 PL-031",
  })
  await dialog(p).getByLabel("逐行补录").check()
  await field(dialog(p), "4.country").fill("JP")
  await button(dialog(p), "预览货物明细").click()
  await expect(dialog(p).locator(".ls-confirm-items")).toContainText("JP")
  await expect(dialog(p).locator(".ls-confirm-items")).toContainText("2 CTN")
  await button(dialog(p), "返回修改").click()
  await expect(field(dialog(p), "4.country")).toHaveValue("JP")
  await button(dialog(p), "预览货物明细").click()
  await save(p, "确认转入")
  await expect(p.locator(".cargo-compare")).toContainText("合计一致")
  await expect(p.locator(".freight-table")).toContainText("30.000 kg")
  await expect(p.locator(".freight-table")).toContainText("日本")
  await link(p, "查看装箱原件 · #4").click()
  await expect(sheet.locator(".ls-focused")).toContainText("Fabric")
  await expect(sheet).toContainText("单票已有货物明细")
  await expect(button(sheet, "转入货物明细")).toHaveCount(0)
  await fit(p)
})

test("withhold a packing table with conflicting values and require review evidence", async ({
  page: p,
  add,
}) => {
  void add
  await p.goto("/inbox")
  await button(p, "导入委托").click()
  await open(p, "导入文件", { subject: "Revision " + unique(), body: "进口待核" })
  await field(dialog(p), "file").setInputFiles({
    name: "check.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(source.replace("5,100,75", "5,120,75")),
  })
  await save(p, "保存")
  const sheet = p.locator(".ls-sheet")
  await expect(sheet).toContainText("明细合计和原表合计不一致")
  await expect(button(sheet, "填入验算合计")).toHaveCount(0)
  await expect(field(p, "weight")).toHaveValue("")
  await sheet.getByRole("checkbox").check()
  await fill(p, { weight: "100", volume: "0.75", packages: "5" })
  await button(p, "确认复核").click()
  await expect(field(p, "note")).toBeFocused()
  await field(p, "note").fill("发货人另行确认末行有误")
  await button(p, "确认复核").click()
  await expect(p.locator("h1 .badge")).toContainText("已核对")
})
