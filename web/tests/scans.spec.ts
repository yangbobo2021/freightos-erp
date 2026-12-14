// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page, type Browser } from "@playwright/test"
import { test, button, fill, save, open, field, dialog, fit, unique, currentRecord } from "./support"

async function fixture(browser: Browser, docs: string[][]) {
  const pad = await browser.newPage({ viewport: { width: 1140, height: 780 } })
  try {
    const pages: Buffer[] = []
    for (const lines of docs) {
      await pad.setContent(
        '<style>*{margin:0;padding:0}</style><main style="font:36px/1.75 Arial, sans-serif;padding:60px">' +
          lines.map((v) => "<div>" + v + "</div>").join("") +
          "</main>",
      )
      pages.push(await pad.screenshot())
    }
    if (pages.length === 1) return pages[0]
    await pad.setContent(
      "<style>*{margin:0;padding:0} img{display:block}</style>" +
        pages
          .map(
            (p) =>
              '<section style="break-after:page"><img width="1140" height="780" src="data:image/png;base64,' +
              p.toString("base64") +
              '"></section>',
          )
          .join(""),
    )
    return await pad.pdf({ width: "1140px", height: "780px", printBackground: true })
  } finally {
    await pad.close()
  }
}

async function reader(p: Page) {
  const session = await (await p.request.get("/api/session/")).json()
  const installed = session.workspaces.find((w: { name: string }) => w.name === "澜桥物流验收").vision
  if (process.env.PORTFOLD_REQUIRE_OCR === "1")
    expect(installed, "The server image must include local OCR").toBe(true)
  return installed
}

test("resolve two local scans against one air enquiry and reopen the line evidence", async ({
  page: p,
  add,
  browser,
}) => {
  test.setTimeout(125000)
  const key = unique()
  const email = "files-" + key + "@example.org"
  await add("customers", { name: "Air supply " + key, email })
  const available = await reader(p)
  const pdf = await fixture(browser, [
    ["AIR EXPORT", "Packages: 42 CTNS", "Gross Weight: 1200 KG", "Volume: 4 CBM"],
    ["空运出口", "毛重: 1400 KG", "Packages: 48 CTNS"],
  ])
  const photo = await fixture(browser, [["PACKING LIST", "Packages: 50 CTNS", "Gross Weight: 1400 KG"]])
  await p.goto("/inbox")
  await button(p, "导入委托").click()
  await button(p, "导入文件").click()
  await fill(dialog(p), { subject: "Air shipment " + key, sender: email, body: "AIR EXPORT PVG to LAX" })
  await field(dialog(p), "file").setInputFiles([
    { name: "air-report.pdf", mimeType: "application/pdf", buffer: pdf },
    { name: "cartons.png", mimeType: "image/png", buffer: photo },
  ])
  await save(p, "保存")
  const file = (name: string) => p.locator(".attachment-evidence").filter({ hasText: name })
  await expect(file("air-report.pdf")).toBeVisible()
  if (!available) {
    await expect(button(file("air-report.pdf"), "本机识别")).toHaveCount(0)
    await expect(field(p, "packages")).toBeEditable()
    return
  }
  const source = new URL(p.url()).pathname
  await button(file("air-report.pdf"), "本机识别").click()
  await expect(p.locator(".scan-summary")).toContainText("已读 2 / 2 页", { timeout: 50000 })
  const packages = p.locator(".scan-item").filter({ hasText: "件数" })
  const weight = p.locator(".scan-item").filter({ hasText: "毛重 (kg)" })
  await expect(packages).toContainText("来源有差异")
  await expect(packages).toContainText("42")
  await expect(packages).toContainText("48")
  await expect(weight).toContainText("1400")
  await expect(weight).toContainText("1200")
  await expect(field(p, "weight")).toHaveValue("")
  await button(packages.locator(".scan-option").last(), "定位").click()
  await expect(p.locator(".scan-lines .marked")).toContainText("48")
  await button(file("cartons.png"), "本机识别").click()
  await expect(packages).toContainText("50", { timeout: 50000 })
  await expect(p.locator(".scan-originals option")).toHaveCount(2)
  await field(p, "volume").fill("5")
  const apply = button(p, "将建议填入表单")
  if (await apply.count()) await apply.click()
  await expect(field(p, "volume")).toHaveValue("5")
  await expect(field(p, "packages")).toHaveValue("")
  await expect(field(p, "weight")).toHaveValue("")
  await packages.locator(".scan-option").last().getByRole("button", { name: /采用/ }).click()
  await expect(field(p, "packages")).toHaveValue("50")
  await weight.locator(".scan-option").first().getByRole("button", { name: /采用/ }).click()
  await field(p, "weight").fill("1375")
  await button(p, "确认复核").click()
  await expect(p.getByText(/请逐项确认扫描差异/)).toBeVisible()
  await button(weight, "确认当前值").click()
  await p.setViewportSize({ width: 360, height: 800 })
  await fit(p)
  await button(p, "确认复核").click()
  await expect(p.locator(".scan-trace")).toBeVisible()
  await p.reload()
  await p.locator(".scan-trace summary").click()
  await expect(p.locator(".scan-trace")).toContainText("已调整 · 1375")
  await expect(p.locator(".scan-trace")).toContainText("已采用 · 50")
  await fit(p)
  const record = await currentRecord(p, source)
  expect(record.scan_review.sources).toHaveLength(2)
  expect(record.scan_review.confirmed).toEqual(["packages", "weight"])
  expect(record.fields.weight).toBe("1375")
  expect(record.fields.packages).toBe("50")
})

test("read a local supplier image and keep unsubmitted costs out of billing", async ({
  page: p,
  add,
  browser,
}) => {
  test.setTimeout(80000)
  await add("customers", { name: "Freight arrival " + unique() })
  const available = await reader(p)
  const photo = await fixture(browser, [
    ["Invoice No: AP2486", "Supplier: Atlas Forwarding", "Currency: USD", "Total: 900.00"],
  ])
  await p.goto("/payables")
  await open(p, "收录账单")
  await field(dialog(p), "file").setInputFiles({
    name: "supplier.png",
    mimeType: "image/png",
    buffer: photo,
  })
  await save(p, "收录并读取")
  await expect(field(p, "reference")).toHaveValue("")
  if (!available) {
    await expect(button(p, "本机识别")).toHaveCount(0)
    return
  }
  await button(p, "本机识别").click()
  await button(dialog(p), "确认").click()
  await expect(dialog(p)).toHaveCount(0, { timeout: 50000 })
  await expect(field(p, "reference")).toHaveValue("AP2486")
  await expect(p.locator(".ap-text")).toContainText("900.00")
  await expect(p.locator(".scan-summary")).toContainText("已读 1 / 1 页")
  const record = await currentRecord(p, new URL(p.url()).pathname)
  expect(record.linked).toBe(false)
  expect(record.results).toHaveLength(0)
  expect(record.extracted.scan.positions[0].page).toBe(1)
  await p.setViewportSize({ width: 375, height: 800 })
  await fit(p)
})
