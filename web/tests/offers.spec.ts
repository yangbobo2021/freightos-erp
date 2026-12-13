// SPDX-FileCopyrightText: 2026 yangbobo2021
import { readFileSync } from "node:fs"
import { createHash } from "node:crypto"
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { button, dialog, field, fill, fit, open, save, test, unique } from "./support"

test("record an issued offer, reprice with approval and trace customer consent to the shipment", async ({
  page: p,
  add,
}) => {
  const label = "广智纸业 " + unique()
  const org = await add("customers", { name: label, email: "trades-" + unique() + "@example.org" })
  const mail = await add("inbox", { subject: "合作询价 " + unique(), body: "空运出口，普货，包装纸" })
  const facts = {
    mode: "air",
    direction: "export",
    origin: "CNPVG",
    destination: "DEHAM",
    category: "general",
    equipment: "LOOSE",
    quantity: "1",
    goods: "包装纸",
    weight: "130",
    volume: "1.9",
    packages: "34",
    deliver_by: day(10),
  }
  await add("inbox/" + mail.id + "/review", { customer: org.id, fields: facts }, mail.version)
  const offer = await add("quotes", {
    ...facts,
    basis: "chargeable",
    carrier: "Sun Air",
    currency: "USD",
    buy: "2.20",
    sell: "3.40",
    customer: org.id,
    valid_until: day(12),
    enquiry: mail.id,
    enquiry_version: mail.version + 1,
    estimated_on: day(4),
    customer_terms: "仅含机场到机场运费",
    notes: "PRIVATE DETAILS",
  })
  const path = "/quotes/" + offer.id
  await p.goto(path)
  const approve = async () => {
    await open(p, "批准报价")
    await save(p)
    await expect(p.locator("article.only-print")).toContainText("仅含机场到机场运费")
    await expect(p.locator("article.only-print")).not.toContainText("PRIVATE DETAILS")
    await open(p, "登记出具报价", { evidence: "邮件交接 " + unique() })
    await expect(field(dialog(p), "recipient")).toHaveValue(/trades-/)
    await save(p, "登记出具")
    await expect(p.locator(".client-events")).toContainText("邮件交接")
    const download = p.waitForEvent("download")
    await button(p, "下载出具记录 · JSON").click()
    const bytes = readFileSync(await (await download).path())
    expect(JSON.parse(bytes.toString()).terms).toBe("仅含机场到机场运费")
    expect(bytes.toString()).not.toMatch(/PRIVATE DETAILS|margin|buy/)
    await expect(p.locator(".file-hash")).toContainText(createHash("sha256").update(bytes).digest("hex"))
  }
  await approve()
  await open(p, "登记客户反馈", { evidence: "客户要求调整运费" })
  await field(dialog(p), "kind").selectOption("change")
  await save(p, "保存反馈")
  await expect(p.locator("h1 .badge")).toContainText("作废")
  await open(p, "重新核价", { buy: "2.20", sell: "3.25", estimated_on: day(5) })
  await expect(field(dialog(p), "weight")).toHaveValue("130.000")
  await save(p, "保存")
  await expect(p).not.toHaveURL(path)
  await expect(p.locator("h1 .badge")).toHaveText("待审批")
  await expect(p.locator('a[href="' + path + '"]')).toContainText("改报自")
  await approve()
  await open(p, "登记客户反馈")
  await field(dialog(p), "kind").selectOption("accepted")
  await fill(dialog(p), { evidence: "PO-" + unique() })
  await expect(dialog(p)).toContainText("核实成交后再转单")
  await save(p, "保存反馈")
  await expect(p.locator(".client-reply")).toContainText("客户已接受")
  await p.setViewportSize({ width: 390, height: 800 })
  await fit(p)
  await open(p, "确认成交并转单", { evidence: "客户采购确认" })
  await save(p)
  await expect(p.locator(".client-commitment")).toContainText(day(10))
  const url = new URL(p.url()).pathname
  await p.locator(".client-commitment a").click()
  await expect(p).toHaveURL(new RegExp("/inbox/" + mail.id + "$"))
  await expect(p.locator(".enquiry-progress > a")).toHaveCount(2)
  await expect(p.locator(".enquiry-progress")).toContainText("客户要求改价")
  await expect(p.locator(".enquiry-progress")).toContainText("客户已接受")
  await expect(p.locator(".client-commitment a")).toHaveAttribute("href", url)
  await fit(p)
  await button(p, "个人菜单").click()
  await button(p, "English").click()
  await expect(p.locator(".enquiry-progress")).toContainText("Revision requested")
  await fit(p)
})
