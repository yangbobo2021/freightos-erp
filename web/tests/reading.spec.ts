// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, unique, dialog, open, button, field, fit, save, currentRecord } from "./support"

test("Resolve pasted mass and delivery evidence before preparing an air quote", async ({
  page: p,
  add,
}) => {
  const id = unique(),
    email = "read-" + id + "@example.org",
    customer = await add("customers", { name: "矩桥 " + id, email })
  await add("rates", {
    carrier: "Sky " + id,
    mode: "air",
    direction: "export",
    origin: "CAN",
    destination: "FRA",
    category: "general",
    equipment: "LOOSE",
    valid_from: day(-1),
    valid_until: day(20),
    basis: "chargeable",
    currency: "USD",
    sell: "4.2",
    buy: "2.3",
    transit_days: 2,
  })
  const raw = [
    "空运出口 CAN 经 DOH 至 FRA 普货 1 x LOOSE",
    "品名：展示架",
    "毛重：100 kg，12 件，体积 0.18 CBM",
    "更正，毛重：120 磅",
    "最晚到达 " + day(1) + " 改为 " + day(5),
    email,
  ].join("\n")
  const item = await add("briefs", { customer: customer.id, text: raw, as_enquiry: true })
  await p.setViewportSize({ width: 360, height: 780 })
  await p.goto("/studio/" + item.id)
  await expect(p.getByRole("alert")).toContainText("逐项选择")
  await expect(p.locator(".reading-choices")).toContainText("第 4 行")
  await expect(p.locator(".reading-choices")).toContainText("54.431")
  await expect(button(p, "生成待审报价")).toHaveCount(0)
  await fit(p)
  await open(p, "修订并重算")
  const choice = dialog(p).locator(".reading-pick").filter({ hasText: "120 磅" })
  await choice.click()
  await expect(choice).toHaveAttribute("aria-pressed", "true")
  await expect(field(dialog(p), "weight")).toHaveValue("54.431")
  await field(dialog(p), "weight").fill("54.432")
  await expect(choice).toHaveAttribute("aria-pressed", "false")
  await choice.click()
  await dialog(p).locator(".reading-pick").filter({ hasText: "改为" }).click()
  await expect(field(dialog(p), "deliver_by")).toHaveValue(day(5))
  await fit(p)
  await save(p)
  await expect(p).not.toHaveURL(new RegExp("studio/" + item.id + "$"))
  await expect(p.locator(".offer-option.picked")).toContainText("Sky " + id)
  await expect(p.locator(".change-summary").first()).toContainText("54.431")
  const evidence = p.locator(".evidence-fields > div").filter({ hasText: "54.431" }).locator("details")
  await evidence.locator("summary").click()
  await expect(evidence).toContainText("第 4 行")
  await expect(evidence).toContainText("120 磅")
  await fit(p)
  await open(p, "生成待审报价")
  await save(p)
  await expect(p.locator(".plan-state")).toHaveText("已执行")
  const row = await currentRecord(p, "/briefs/" + p.url().split("/").pop())
  const origin = await currentRecord(p, "/inbox/" + row.enquiry)
  expect(row.brief.deadline).toEqual(day(5))
  expect(origin.fields.weight).toEqual("54.431")
  expect(origin.candidates.weight.map((v: { line: number }) => v.line)).toEqual([3, 4])
  expect((await currentRecord(p, "/quotes/" + row.quote)).state).toBe("draft")
  await p.goto("/inbox/" + row.enquiry)
  await expect(p.locator(".sources-list")).toContainText("毛重：120 磅")
  await fit(p)
})

test("Review two lines in the same incoming original including unlabelled units", async ({
  page: p,
  add,
}) => {
  const item = await add("inbox", {
    subject: "核实件重 " + unique(),
    body: "GW 123 kg\nGW 150 kg\nVolume: 0.6",
  })
  await p.goto("/inbox/" + item.id)
  await expect(p.locator(".sources-list")).toContainText("未写单位，默认 m³")
  await button(p, "确认复核").click()
  await expect(p.getByRole("alert")).toContainText("逐项核实")
  await p.locator(".review-conflicts button").filter({ hasText: "第 2 行" }).click()
  await expect(field(p, "weight")).toHaveValue("150")
  await button(p, "确认复核").click()
  await expect(button(p, "创建报价")).toBeEnabled()
  await p.reload()
  await expect(field(p, "weight")).toHaveValue("150")
  await p.setViewportSize({ width: 320, height: 720 })
  await fit(p)
})

test("Compare pasted lines with the stated total on a phone before using it", async ({
  page: p,
  add,
}) => {
  await p.setViewportSize({ width: 320, height: 720 })
  const lines = [
    "品名：展示样品",
    "Goods\tPackages\tGross weight (lb)\tCBM",
    "One\t2\t100\t0.45",
    "Two\t1\t50\t0.30",
  ]
  for (const [stated, valid] of [
    [150, true],
    [180, false],
  ] as const) {
    const body = [...lines, "Total\t3\t" + stated + "\t0.75"].join("\n")
    const item = await add("inbox", { subject: "空运出口 PVG→FRA " + unique(), body })
    await p.goto("/inbox/" + item.id)
    const table = p.locator(".reading-table")
    await expect(table.locator("summary")).toContainText("核对文本中的表格")
    if (valid) await table.locator("summary").click()
    await expect(table.locator("b")).toHaveText(/第 2–5 行/)
    await expect(table.locator("p")).toBeVisible()
    await expect(table.locator("p")).toHaveText(valid ? "明细与合计一致" : "明细与合计无法核对")
    await expect(field(p, "packages")).toHaveValue(valid ? "3" : "")
    await expect(field(p, "weight")).toHaveValue(valid ? "68.039" : "")
    await expect(field(p, "volume")).toHaveValue(valid ? "0.750" : "")
    await fit(p)
  }
})
