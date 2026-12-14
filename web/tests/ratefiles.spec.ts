// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Locator } from "@playwright/test"
import { readFileSync } from "node:fs"
import { execFileSync } from "node:child_process"
import { day } from "../src/labels"
import { test, button, field, dialog, fit, unique, save, colleague } from "./support"

async function fits(box: Locator) {
  await expect.poll(() => box.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
}

test("map a bilingual air tariff, rate each side and verify the original after a revision", async ({
  page: p,
  add,
  browser,
}) => {
  const ref = unique()
  const name = "air-" + ref + ".csv"
  const source = (carrier: string) =>
    Buffer.from(
      [
        "Tariff from booking desk",
        "",
        "AOL,AOD,airline,Mode,Equipment,Basis,CCY,Buy,Sell,Valid from,Valid to,Transit days,Buy +100 KG,FN 100,Higher +100 KG,Review team",
        "CAN,BKK," +
          carrier +
          ",空运,LOOSE,计费重量,USD,5,6," +
          day(-1) +
          "," +
          day(60) +
          ",2,4,5.9,是,Desk",
      ].join("\n"),
    )
  const first = source("Nira " + ref)
  await p.goto("/rates")
  const box = dialog(p)
  await button(p, "批量导入").click()
  await field(box, "file").setInputFiles({ name, mimeType: "text/csv", buffer: first })
  await button(box, "识别表头").click()
  await expect(box.getByLabel("表头行")).toHaveValue("3")
  await expect(box.getByLabel(/列用途 #13 /)).toHaveValue("buy@")
  await expect(box.getByLabel("起算公斤 #13")).toHaveValue("100")
  await box.getByLabel(/列用途 #14 /).selectOption("sell@")
  await box.getByLabel("起算公斤 #14").fill("100")
  await box.getByLabel(/列用途 #16 /).selectOption("skip")
  await box.getByLabel("单元数量").fill("1")
  await box.getByLabel("毛重 (kg)").fill("92")
  await box.getByLabel("体积 (m³)").fill("0.300")
  await button(box, "校验并试算").click()
  await expect(box.locator(".rf-total")).toContainText("400.00")
  await expect(box.locator(".rf-total")).toContainText("552.00")
  await expect(box.locator(".rf-summary")).toContainText("152.00")
  await expect(box.locator(".rf-line")).toContainText("进档 +100")
  await expect(box.locator(".rf-line")).toContainText("92 kg × USD 6.00")
  await expect(box.locator(".rf-review-summary")).toContainText("Review team")
  await button(box, "调整列或货量").click()
  await expect(box.getByLabel("毛重 (kg)")).toHaveValue("92")
  await expect(box.getByLabel(/列用途 #14 /)).toHaveValue("sell@")
  await button(box, "校验并试算").click()
  await button(box, "确认导入 1 条").click()
  await expect(box.getByRole("checkbox")).not.toBeChecked()
  await box.getByRole("checkbox").check()
  await button(box, "确认导入 1 条").click()
  await expect(box).toHaveAccessibleName("运价来源")
  await expect(box.locator(".rf-file-heading")).toContainText(name)
  const download = p.waitForEvent("download")
  await button(box, "下载原表").click()
  expect(readFileSync(await (await download).path())).toEqual(first)
  await box.getByRole("link", { name: /查看运价/ }).click()
  await expect(p.locator(".rf-source-link")).toContainText("第 4 行")
  await button(p, "编辑").click()
  await field(box, "buy").fill("5.12")
  await save(p, "保存")
  await p.locator(".rf-source-link").click()
  await expect(box.locator(".rf-difference")).toContainText("5.00")
  await expect(box.locator(".rf-difference")).toContainText("5.12")
  await p.keyboard.press("Escape")
  await p.goto("/rates")
  await button(p, "批量导入").click()
  await field(box, "file").setInputFiles({ name, mimeType: "text/csv", buffer: source("Lira " + ref) })
  await button(box, "识别表头").click()
  await expect(box.getByLabel(/列用途 #14 /)).toHaveValue("")
  await button(box, "沿用上次列对应").click()
  await expect(box.getByLabel(/列用途 #16 /)).toHaveValue("skip")
  await expect(box.getByLabel("起算公斤 #14")).toHaveValue("100")
  await p.keyboard.press("Escape")
  const auditor = await colleague(browser, add, "auditor")
  await auditor.goto("/rates")
  await button(auditor, "导入批次").click()
  await dialog(auditor)
    .getByRole("button", { name: new RegExp(name) })
    .click()
  await expect(dialog(auditor).locator(".rf-revised")).toContainText("5.12")
  await expect(button(auditor, "批量导入")).toHaveCount(0)
  await auditor.close()
})

test("preview a two sheet workbook in English at phone width and locate broken references", async ({
  page: p,
  add,
}) => {
  void add
  await p.goto("/rates")
  await p.locator(".lang").click()
  await p.setViewportSize({ width: 375, height: 792 })
  await button(p, "Import").click()
  const box = dialog(p)
  const download = p.waitForEvent("download")
  await button(box, "Rates and breaks").click()
  const out = await (await download).path()
  const make = (id: string) =>
    execFileSync("../.venv/bin/python", [
      "-c",
      [
        "import io,sys,openpyxl",
        "book=openpyxl.load_workbook(io.BytesIO(open(sys.argv[1],'rb').read()))",
        "book['rates'].append(['A101','BKK','CAN',sys.argv[5],'air','import','general','LOOSE','chargeable','USD',5,6,50,60,6000,0.5,sys.argv[2],sys.argv[3],2,True])",
        "book['breaks'].append([sys.argv[4],100,4,5.9,True])",
        "raw=io.BytesIO()",
        "book.save(raw)",
        "sys.stdout.buffer.write(raw.getvalue())",
      ].join("\n"),
      out,
      day(-1),
      day(20),
      id,
      "Nira " + unique(),
    ])
  for (const ref of ["missing", "A101"]) {
    await field(box, "file").setInputFiles({
      name: "rates.xlsx",
      mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      buffer: make(ref),
    })
    await button(box, "Read headings").click()
    await button(box, "Breaks · 1").click()
    await expect(box.getByLabel(/Map column #5 /)).toHaveValue("higher")
    await fits(box)
    await box.getByLabel("Weight (kg)").fill("92")
    await box.getByLabel("Volume (m³)").fill("0.3")
    await button(box, "Validate and rate").click()
    if (ref === "missing") {
      await expect(box.locator(".sheet-errors")).toContainText("breaks · Row 2")
      await expect(box.locator(".sheet-errors")).toContainText("Line ID")
      await button(box, "Replace file").click()
    }
  }
  await expect(box.locator(".rf-total")).toContainText("400.00")
  await expect(box.locator(".rf-inside")).toContainText("Break sheet rows · 2")
  await fits(box)
  await button(box, "Import 1 rate").click()
  await expect(box).toHaveAccessibleName("Rate source")
  await expect(box.locator(".rf-inside")).toContainText("Import")
  await box.locator("summary").click()
  await fits(box)
  await fit(p)
})
