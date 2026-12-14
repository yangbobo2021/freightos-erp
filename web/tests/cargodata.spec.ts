// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Browser, type Page } from "@playwright/test"
import { approve, certificateSource, fileApplication, recordIssue, status } from "./certificates"
import { day } from "../src/labels"
import {
  type Add,
  button,
  colleague,
  dialog,
  field,
  fill,
  fit,
  lookup,
  open,
  printedPage,
  save,
  test,
  unique,
} from "./support"

test("check an authorized ocean declaration from an original, print it after review and recall the edition", async ({
  add,
  page: p,
  browser,
}) => {
  await reviewDeclaration("ocean", p, add, browser)
})

test("Recheck an air import against a replacement edition after independent issuance and keep the original", async ({
  page: p,
  add,
  browser,
}) => {
  await reviewDeclaration("air", p, add, browser)
})

async function reviewDeclaration(mode: "ocean" | "air", p: Page, add: Add, browser: Browser) {
  const key = unique()
  const air = mode === "air"
  const scope = mode.toUpperCase() + "-DE"
  const account = await add("customers", { name: mode + " " + key })
  const quantity = { packages: 6, weight: 360, volume: 3, goods: "Test article", category: "hazardous" }
  const job = await add("shipments", {
    customer: account.id,
    origin: air ? "CNPVG" : "CNSHA",
    destination: air ? "DEFRA" : "DEHAM",
    direction: air ? "import" : "export",
    mode,
    equipment: air ? "LOOSE" : "LCL",
    quantity: 1,
    shipper: "Issuer " + key,
    consignee: "Agent " + key,
    ...quantity,
  })
  await add("cargo", {
    ...quantity,
    shipment: job.id,
    net: "310",
    marks: "Lab-" + key,
    sku: "REF-" + key,
    package_type: "CTN",
    country: "CN",
    clearance_ref: "Existing source",
  })
  const original = await certificateSource(add, job.id, "Source declaration " + key)
  const manager = await colleague(browser, add, "manager")
  try {
    async function activate(replacement = false) {
      await p.goto("/work/cargo-editions")
      await open(p, "导入授权资料", {
        edition: (replacement ? "Revision-" : "Training-") + key,
        publisher: "Test organization",
        as_of: day(-2),
        review_by: day(14),
        evidence: "Synthetic data",
      })
      await field(dialog(p), "mode").selectOption(mode)
      await field(dialog(p), "jurisdiction").selectOption("DE")
      const content =
        "key,identifier,classification,name,group,source\nQA-1,DEMO-A,FICTION,Test designation,TEST,Reference " +
        (replacement ? 2 : 1) +
        "\n"
      await field(dialog(p), "data").setInputFiles({
        name: "training.csv",
        mimeType: "text/csv",
        buffer: Buffer.from(content),
      })
      await expect(field(dialog(p), "data-text")).toHaveValue(content)
      await save(p, "保存")
      await expect(p.locator("h1 .badge")).toHaveText("待审")
      const edition = p.url()
      await manager.goto(edition)
      await expect(manager.locator("main")).toContainText("Test designation")
      await open(manager, "复核启用", { evidence: "Source and intended use confirmed" })
      await field(dialog(manager), "decision").selectOption("accept")
      await save(manager)
      await status(manager, "在用")
      return edition
    }
    const edition = await activate()
    await p.goto("/work/certificates")
    await open(p, "建立证明申请", {
      applicant: "Sender",
      authority: "Issuer",
      scheme: "Training-" + key,
      required_by: day(2),
    })
    await lookup(p, "shipment", job.number)
    await field(dialog(p), "kind").selectOption("declaration")
    await field(dialog(p), "jurisdiction").selectOption("DE")
    await save(p, "保存")
    await open(p, "核对危险货物声明", {
      reference: "Existing statement " + key,
      travel: day(1),
      "records-0-key": "QA-1",
      "records-0-identifier": "DEMO-A",
      "records-0-classification": "FICTION",
      "records-0-group": "TEST",
      "records-0-invoice": "Sheet 1",
    })
    await expect(field(dialog(p), "records-0-basis")).toHaveValue("Existing source")
    await lookup(p, "original", original)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("Test designation")
    await expect(dialog(p)).toContainText(scope)
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), { evidence: "Source and mandate checked" })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    await expect(button(p, "单据与打印")).toHaveCount(0)
    await approve(p, manager)
    await button(manager, "单据与打印").click()
    await manager.getByLabel("打印语言").selectOption("en")
    await expect(manager.locator(".work-print")).toContainText("Test designation")
    const pdf = await printedPage(manager)
    expect(pdf).toContain("Unsigned")
    expect(pdf).toContain("Lab-" + key)
    expect(pdf).toContain(scope)
    if (air) {
      const file = p.url()
      const cert = "CERT-" + key
      await fileApplication(p, "FILE-" + key, 8)
      const doc = await certificateSource(add, job.id, "Externally issued " + key)
      await recordIssue(p, manager, doc, cert)
      await activate(true)
      await p.goto(file)
      await status(p, "需核实处置")
      await expect(p.locator("main")).toContainText(cert)
      await expect(p.locator("main")).toContainText(doc)
      await expect(button(p, "核对危险货物声明")).toHaveCount(0)
    } else {
      await manager.goto(edition)
      await open(manager, "停止使用", { evidence: "Recalled by source" })
      await save(manager)
      await p.reload()
      await status(p, "待补料")
    }
    await p.setViewportSize({ width: 375, height: 812 })
    await expect(button(p, "单据与打印")).toHaveCount(0)
    await fit(p)
  } finally {
    await manager.close()
  }
}
