// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, dialog, button, field, lookup, unique, fill, save, fit, colleague } from "./support"
import { day } from "../src/labels"
import { approve, certificateSource, fileApplication, hour, recordIssue, status } from "./certificates"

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

test("File a corrected certificate and scope the document proposal to each article and origin", async ({
  page: p,
  add,
  browser,
}) => {
  test.slow()
  const key = unique()
  const customer = await add("customers", { name: "Alloy " + key })
  const job = await add("shipments", {
    customer: customer.id,
    origin: "CNSHA",
    destination: "DEHAM",
    equipment: "LCL",
    quantity: 1,
    goods: "Retail assortment",
    packages: 5,
    weight: 250,
    volume: 5,
  })
  for (const [country, goods, category, n] of [
    ["CN", "Blue cups", "general", 2],
    ["VN", "Canned fruit", "food", 3],
  ] as const) {
    await add("cargo", {
      shipment: job.id,
      country,
      goods,
      category,
      packages: n,
      weight: n * 50,
      volume: n,
      hs_code: "123456",
      sku: "ITEM-" + country,
      lot: "LOT-" + country,
      package_type: "CTN",
      clearance_ref: "Review " + country,
    })
  }
  for (const kind of ["invoice", "packing", "hbl"])
    await certificateSource(add, job.id, kind + " " + key, kind)
  await p.goto("/work/certificates")
  await open(p, "建立证明申请", {
    applicant: "Producer " + key,
    authority: "Chamber " + key,
    scheme: "Fictional agreement",
    required_by: day(2),
  })
  await lookup(p, "shipment", job.number)
  for (const [name, value] of [
    ["kind", "origin"],
    ["jurisdiction", "DE"],
    ["country", "CN"],
  ])
    await field(dialog(p), name).selectOption(value)
  await save(p, "保存")
  await status(p, "待准备")
  const application = p.url()
  const manager = await colleague(browser, add, "manager")
  try {
    for (const revision of [1, 2]) {
      await open(p, "按货项整理")
      await button(dialog(p), "查看方案").click()
      await expect(dialog(p).locator(".work-choice")).toContainText("Blue cups")
      await expect(dialog(p).locator(".work-choice")).not.toContainText("Canned fruit")
      await button(dialog(p), "核对方案").click()
      await expect(field(dialog(p), "items-0-evidence")).toHaveValue("Review CN")
      await fill(dialog(p), {
        "items-0-invoice": "INV-1 / 1",
        "items-0-criterion": "Test evidence " + revision,
        evidence: revision === 1 ? "Customer instruction" : "Supplement confirmed",
      })
      await save(p)
      await approve(p, manager)
      await fileApplication(p, "REQ-" + key + "-" + revision, revision === 1 ? 8 : 12)
      if (revision === 1) {
        await open(p, "登记答复与签发", { at: hour(10), evidence: "Additional verification needed" })
        await field(dialog(p), "decision").selectOption("return")
        await save(p)
        await status(p, "待补料")
      }
    }
    const cert = "CO-" + key
    const doc = await certificateSource(add, job.id, "Issued origin certificate " + key)
    await recordIssue(p, manager, doc, cert)
    const log = manager.locator(".work-block").filter({ hasText: "申报历史" })
    await expect(log).toContainText("Additional verification needed")
    await expect(log).toContainText("REQ-" + key + "-2")
    await p.goto("/work/dossiers")
    await open(p, "新建交单", {
      recipient: "Alloy " + key,
      due: day(1),
      instruction: "Check each country of origin",
    })
    await lookup(p, "shipment", job.number)
    await save(p, "保存")
    await open(p, "建议交单清单")
    await field(dialog(p), "origin").selectOption("origin")
    await button(dialog(p), "查看方案").click()
    const plan = dialog(p).locator(".work-choice")
    await expect(plan).toContainText("4 / 6")
    await expect(plan).toContainText("检验检疫证明")
    await expect(plan).toContainText("ITEM-CN")
    await expect(plan).toContainText("ITEM-VN")
    await expect(plan).toContainText(cert)
    await expect(plan).toContainText("DE / Fictional agreement")
    await expect(plan.locator('a[href="' + new URL(application).pathname + '"]')).toContainText(cert)
    await button(plan, "核对方案").click()
    await expect(field(dialog(p), "items-3-country")).toHaveValue("CN")
    await expect(field(dialog(p), "items-3-certificate")).toHaveValue(new RegExp(cert))
    await expect(field(dialog(p), "items-4-country")).toHaveValue("VN")
    await expect(field(dialog(p), "items-4-certificate")).toHaveValue("")
    await fill(dialog(p), { evidence: "Scope verified, chase open documents" })
    await save(p)
    await expect(p.locator("main")).toContainText("非优惠原产地证明 · VN")
    await expect(button(p, "提交交单复核")).toHaveCount(0)
    await manager.goto(application)
    await open(manager, "撤销或终止", { evidence: "Chamber withdrawal " + key })
    await save(manager)
    await status(manager, "已撤销")
    await p.setViewportSize({ width: 375, height: 850 })
    await p.reload()
    await status(p, "待补正")
    await expect(p.locator("main")).toContainText("Chamber withdrawal " + key)
    await fit(p)
  } finally {
    await manager.close()
  }
})
