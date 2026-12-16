// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { fileURLToPath } from "node:url"
import { day } from "../src/labels"
import { button, dialog, field, fill, open, save } from "./support"

export const sample = (name: string) =>
  fileURLToPath(new URL("../../docs/rfq-practice/" + name, import.meta.url))

export async function preview(p: Page) {
  const response = p.waitForResponse(
    (r) => r.url().endsWith("/api/actions/preview/") && r.request().method() === "POST",
  )
  await button(dialog(p), "预览影响").click()
  const value = await response
  expect(value.ok(), (await value.text()).slice(0, 250)).toBeTruthy()
  await expect(dialog(p).locator(".rq-impact")).toBeVisible()
  return value.json()
}
export async function act(p: Page) {
  await preview(p)
  await save(p, "确认执行")
}
export async function ask(p: Page, text: string) {
  const panel = dialog(p)
  await panel.getByLabel("业务问题").fill(text)
  const reply = p.waitForResponse(
    (r) => r.url().endsWith("/api/assist/") && r.request().method() === "POST",
  )
  await button(panel, "提问").click()
  const value = await reply
  expect(value.ok(), (await value.text()).slice(0, 250)).toBeTruthy()
  return value.json()
}

export async function supplier(
  p: Page,
  name: string,
  carrier: string,
  rate: string,
  days: string,
  expected: string,
  file: string,
) {
  await open(p, "登记供应商询价", {
    supplier: name,
    service: "机场到机场",
    evidence: "QY-017 询价邮件 " + name,
  })
  await act(p)
  const bid = p.locator(".rq-bid").filter({ hasText: name })
  await button(bid, "登记回价").click()
  await fill(dialog(p), {
    carrier,
    buy: rate,
    transit_days: days,
    valid_until: day(12),
    conditions: "仅内部核价",
    evidence: "书面确认 " + file,
  })
  await field(dialog(p), "currency").selectOption("USD")
  await button(dialog(p), "添加采购附加费").click()
  await fill(dialog(p), { extra_item: "安检", extra_buy: "20.00" })
  await preview(p)
  // 1.3 m³ at 6,000 cm³/kg rounds up to 217 kg, above the 120 kg gross weight.
  await expect(dialog(p).locator(".rq-impact")).toContainText("217.000")
  await expect(dialog(p).locator(".rq-impact")).toContainText(expected)
  await save(p, "确认执行")
  await expect(bid).toContainText("USD " + expected)
  await bid.locator("summary").click()
  await button(bid, "上传回价原件").click()
  await fill(dialog(p), { evidence: "原始回价" })
  await field(dialog(p), "file").setInputFiles(sample(file))
  return bid
}
