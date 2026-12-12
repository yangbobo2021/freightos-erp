// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, dialog, button, field, lookup, unique, fill, save, fit, colleague } from "./support"
import { day } from "../src/labels"

test("suggest reviewed trade files, obtain a second review and download a reconciled batch", async ({
  page: p,
  add,
  browser,
}) => {
  const key = unique()
  const customer = await add("customers", { name: "Nord " + key })
  const j = await add("shipments", {
    customer: customer.id,
    equipment: "LCL",
    quantity: 1,
    goods: "Sample stools",
    origin: "CNSHA",
    destination: "DEHAM",
    packages: 5,
    weight: 200,
    volume: 5,
  })
  const numbers: string[] = []
  for (const kind of ["invoice", "packing", "hbl"]) {
    const doc = await add("documents", { shipment: j.id, kind, text: "Sample " + key + " " + kind })
    await add("documents/" + doc.id + "/review", { fields: {}, note: "Approved" }, doc.version)
    numbers.push(doc.number)
  }
  await p.goto("/work/dossiers")
  await open(p, "新建交单", {
    recipient: "Nord " + key,
    due: day(1),
    instruction: "Customer instructions",
  })
  await lookup(p, "shipment", j.number)
  await save(p, "保存")
  await open(p, "建议交单清单")
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText("3 / 3")
  await button(dialog(p), "核对方案").click()
  await expect(field(dialog(p), "items-0-document")).toHaveValue(new RegExp(numbers[0]))
  await fill(dialog(p), { evidence: "Accepted requirements" })
  await save(p)
  for (const n of numbers)
    await expect(p.locator(".work-block").filter({ hasText: "交单清单" })).toContainText(n)
  await open(p, "提交交单复核", { evidence: "Three documents" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待复核")
  const peer = await colleague(browser, add, "customs")
  try {
    await peer.goto(p.url())
    await open(peer, "复核清单", { evidence: "Documents agreed" })
    await field(dialog(peer), "decision").selectOption("accept")
    await save(peer)
    await expect(peer.locator("h1 .badge")).toHaveText("可交接")
    const next = peer.waitForEvent("download", { timeout: 8000 })
    await button(peer, "下载本批文件包").click()
    const file = await next
    expect(file.suggestedFilename()).toMatch(/^DP\d+-R1\.zip$/)
    expect(await file.failure()).toBeNull()
    await fit(peer)
  } finally {
    await peer.close()
  }
  await p.reload()
  await open(p, "登记文件交接", {
    at: day(-1) + "T08:00",
    tracking: "DL-" + key,
    evidence: "Courier handoff",
  })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("等回执")
  await open(p, "登记逐件回执", { at: day(-1) + "T12:00", "items-0-receipt": "First accepted" })
  await field(dialog(p), "items-0-item").selectOption({ index: 1 })
  await save(p)
  await expect(p.locator(".work-block").filter({ hasText: "逐件交接记录" })).toContainText(
    "First accepted",
  )
  await p.setViewportSize({ width: 390, height: 850 })
  await fit(p)
})
