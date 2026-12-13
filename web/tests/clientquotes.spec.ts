// SPDX-FileCopyrightText: 2026 yangbobo2021
import { readFileSync } from "node:fs"
import { createHash } from "node:crypto"
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, button, link, dialog, fit, open, save, unique, fill } from "./support"
import { portal } from "./client"

test("a buyer follows a released air tariff back to the request and accepts before conversion", async ({
  page: p,
  add,
  browser,
}) => {
  const id = unique(),
    customer = await add("customers", { name: "Khiva Arts " + id })
  const guest = await portal(browser, add, customer.id, ["quotes"])
  try {
    await guest.setViewportSize({ width: 375, height: 780 })
    await link(guest, "发起询价").click()
    await fill(guest, {
      subject: "空运出口 PVG - FRA " + id,
      body: "普货 1 x LOOSE\n品名：展示样品\n毛重：100 kg\n体积：1.2 CBM",
    })
    await button(guest, "核对本次资料").click()
    await button(guest, "提交询价").click()
    await expect(guest.locator(".cm-result")).toHaveText("已提交")
    const inquiry = Number(guest.url().split("/").pop())
    const facts = {
      mode: "air",
      direction: "export",
      category: "general",
      equipment: "LOOSE",
      origin: "CNPVG",
      destination: "DEFRA",
      goods: "展示样品",
      weight: "100",
      volume: "1.2",
      quantity: "1",
    }
    const reviewed = await add(
      "inbox/" + inquiry + "/review",
      { customer: customer.id, fields: facts },
      1,
    )
    const q = await add("quotes", {
      ...facts,
      enquiry: inquiry,
      enquiry_version: reviewed.version,
      customer: customer.id,
      carrier: "Cloud Sky",
      basis: "chargeable",
      buy: "1.20",
      sell: "2.6",
      currency: "USD",
      valid_until: day(10),
      estimated_on: day(4),
      customer_terms: "机场到机场，含操作费",
      notes: "CONFIDENTIAL",
    })
    await p.goto("/quotes/" + q.id)
    await open(p, "批准报价")
    await save(p)
    await open(p, "发布到客户门户", { evidence: "VERIFIED CONTACT" })
    await expect(dialog(p)).toContainText("Vida")
    await save(p, "确认发布")
    await expect(p.locator(".client-events")).toContainText("VERIFIED CONTACT")
    await button(guest, "刷新").click()
    await guest.locator(".cm-entry", { hasText: q.number }).click()
    await expect(guest.locator("main")).not.toContainText("VERIFIED CONTACT")
    await expect(guest.locator(".cp-total")).toContainText("USD 520.00")
    await expect(guest.locator("main")).toContainText("机场到机场，含操作费")
    await fit(guest)
    const download = guest.waitForEvent("download")
    await button(guest, "下载原版 · JSON").click()
    const bytes = readFileSync(await (await download).path())
    expect(bytes.toString()).not.toMatch(/CONFIDENTIAL|VERIFIED CONTACT|margin|buy/)
    await expect(guest.locator(".file-hash")).toContainText(
      createHash("sha256").update(bytes).digest("hex"),
    )
    await open(guest, "确认收悉", { note: "已转采购复核" })
    await save(guest, "确认收悉")
    await expect(guest.locator(".cm-result")).toContainText("已收悉")
    await open(guest, "接受报价", { note: "PO-" + id })
    await expect(dialog(guest)).toContainText("订舱以实际确认为准")
    await save(guest, "接受报价")
    await expect(guest.locator(".cm-result")).toContainText("已接受")
    await p.reload()
    await expect(p.locator(".client-events")).toContainText("PO-" + id)
    await expect(p.locator(".client-events")).toContainText("Vida")
    await open(p, "确认成交并转单", { evidence: "采购确认，舱位已核对" })
    await save(p)
    await expect(p).toHaveURL(/\/shipments\/\d+$/)
    await link(guest, "我的报价").first().click()
    await expect(guest.locator(".cm-result")).toContainText("已转单")
    await fit(guest)
    await p.goto("/quotes/" + q.id)
    await open(p, "收回门户查阅", { reason: "已交付至客户采购系统" })
    await save(p, "确认收回")
    await expect(p.locator("main")).toContainText("已收回门户查阅")
    await button(guest, "刷新").click()
    await expect(guest.locator("main")).toContainText("暂无匹配报价")
  } finally {
    await guest.close()
  }
})
