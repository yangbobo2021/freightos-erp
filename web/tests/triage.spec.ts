// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { readFile } from "node:fs/promises"
import {
  button,
  dialog,
  field,
  fill,
  fit,
  test,
  unique,
  save,
  colleague,
  currentRecord,
} from "./support"
import { invoiced } from "./clientfinance"
import { day } from "../src/labels"

async function within(p: Page) {
  await fit(p)
  await expect
    .poll(() => dialog(p).evaluate((d) => d.scrollWidth - d.clientWidth))
    .toBeLessThanOrEqual(1)
}

test("intake keeps the original and requires reasons for conflicting air and ocean notices", async ({
  page: p,
  add,
}) => {
  expect(add).toBeTruthy()
  const code = unique(),
    d = dialog(p)
  await p.goto("/studio")
  const source = [
    "Flight delayed NT218",
    "MAWB 125-" + code,
    "Vessel TIDE revised ETA",
    "Voyage 810W",
  ].join("\n")
  await field(p, "instruction").fill(source)
  await button(p, "导入来件").click()
  await expect(d.getByLabel("或粘贴来件原文")).toHaveValue(source)
  await button(d, "读取并核对").click()
  await expect(d).toContainText("同一份资料有多种用途")
  await expect(d.locator('input[type="radio"]:checked')).toHaveCount(0)
  await expect(d.getByRole("checkbox")).toBeDisabled()
  await d.getByRole("radio", { name: /空运承运通知/ }).check()
  await d.getByRole("checkbox").check()
  await expect(button(d, "登记并继续")).toBeDisabled()
  await d.getByLabel("选择依据").fill("本次核对航空部分")
  await d.getByRole("radio", { name: /水运承运通知/ }).check()
  await expect(d.getByLabel("选择依据")).toHaveValue("")
  await expect(d.getByRole("checkbox")).not.toBeChecked()
  await d.getByLabel("选择依据").fill("船期由船公司另行确认")
  await d.getByRole("checkbox").check()
  await save(p, "登记并继续")
  await expect(p).toHaveURL(/carrier-notices\/\d+$/)
  const current = await currentRecord(p, new URL(p.url()).pathname)
  expect(current.mode).toBe("ocean")
  expect(JSON.stringify(current)).toContain(code)
  await p.goto("/studio")
  await button(p, "导入来件").click()
  const second = "Flight delayed NT219\nAirline reference " + unique()
  await d.getByLabel("或粘贴来件原文").fill(second)
  await button(d, "读取并核对").click()
  await expect(d).toContainText("建议办理 · 空运承运通知")
  await d.getByRole("checkbox").check()
  await save(p, "登记并继续")
  await expect(p).toHaveURL(/carrier-notices\/\d+$/)
  const air = await currentRecord(p, new URL(p.url()).pathname)
  expect(air.mode).toBe("air")
  expect(air.id).not.toBe(current.id)
})

test("intake links the cited line in a long enquiry to a reviewable inbox item", async ({
  page: p,
  add,
}) => {
  expect(add).toBeTruthy()
  await p.setViewportSize({ width: 375, height: 812 })
  await p.goto("/studio")
  await button(p, "导入来件").click()
  const d = dialog(p),
    last = "Please quote PVG-FRA, 12 pallets, 305 kg",
    ref = unique()
  const original = [
    ref,
    ...Array.from({ length: 106 }, (_, i) => "Item " + i),
    last,
    "> Payment reference: OLD",
  ].join("\n")
  await d.getByLabel("或粘贴来件原文").fill(original)
  await button(d, "读取并核对").click()
  await expect(d).toContainText("建议办理 · 客户委托")
  await expect(d).toContainText("已跳过识别出的历史引文")
  await within(p)
  await expect
    .poll(() =>
      d
        .locator(".in-choice")
        .first()
        .evaluate((el) => el.getBoundingClientRect().height),
    )
    .toBeLessThan(60)
  await button(d, "上一页").click()
  await d.locator(".in-marks button").first().click()
  await expect(d.locator('.in-content [aria-current="location"]')).toContainText(last)
  await button(d, "上一步").click()
  await expect(d.getByLabel("或粘贴来件原文")).toHaveValue(original)
  await button(d, "读取并核对").click()
  await d.getByLabel("委托主题").fill("询价 " + ref)
  await d.getByRole("checkbox").check()
  await save(p, "登记并继续")
  await expect(p).toHaveURL(/inbox\/\d+$/)
  const record = await currentRecord(p, new URL(p.url()).pathname)
  expect(record.subject).toBe("询价 " + ref)
  expect(record.body).toContain(last)
  await fit(p)
})

test("intake matches one supplier attachment and preserves the full email on mobile", async ({
  page: p,
  add,
}) => {
  expect(add).toBeTruthy()
  const ref = "AP-" + unique(),
    second = "Invoice No: " + ref + "\nGrand total: USD 175.89"
  const filename = "supplier-" + unique() + "-international-transport-and-handling-invoices.eml"
  const packet = Buffer.from(
    [
      "From: Finance <billing@example.org>",
      "Subject: Supplier invoices",
      "MIME-Version: 1.0",
      'Content-Type: multipart/mixed; boundary="document-set"',
      "",
      "--document-set",
      "Content-Type: text/plain; charset=utf-8",
      "",
      "Two invoices",
      "",
      ...[
        ["first.txt", "Invoice No: VEND23\nGrand total: USD 201.81"],
        ["second.txt", second],
      ].flatMap(([name, content]) => [
        "--document-set",
        "Content-Type: text/plain; charset=utf-8",
        "Content-Transfer-Encoding: base64",
        'Content-Disposition: attachment; filename="' + name + '"',
        "",
        Buffer.from(content).toString("base64"),
      ]),
      "--document-set--",
      "",
    ].join("\r\n"),
  )
  await p.goto("/studio")
  await button(p, "个人菜单").click()
  await button(p, "English").click()
  await p.setViewportSize({ width: 360, height: 780 })
  await button(p, "Import email").click()
  const d = dialog(p)
  await d
    .getByLabel("Inbound file")
    .setInputFiles({ name: filename, mimeType: "message/rfc822", buffer: packet })
  await within(p)
  await button(d, "Read and review").click()
  await expect(d).toContainText("Suggested workflow · Supplier document")
  await expect(d.getByRole("checkbox")).toBeDisabled()
  await d.getByLabel("Document to match").selectOption("2")
  await expect(d.locator(".in-content")).toContainText(ref)
  await expect(d.locator(".in-content")).not.toContainText("VEND23")
  await within(p)
  await d.getByRole("checkbox").check()
  await save(p, "Save and continue")
  await expect(p).toHaveURL(/payables\/\d+$/)
  await expect(p.locator(".ap-envelope")).toContainText(filename)
  await expect(p.locator(".ap-envelope")).toContainText("Attachment 2")
  const receipt = await currentRecord(p, new URL(p.url()).pathname)
  expect(receipt.extracted.reference).toBe(ref)
  expect(receipt.message.part).toBe(2)
  const downloaded = p.waitForEvent("download")
  await button(p, "Download email").click()
  const file = await downloaded
  expect(file.suggestedFilename()).toBe(filename)
  expect(await readFile(await file.path())).toEqual(packet)
  await fit(p)
})

test("intake passes the exact payment to finance and retains its pending balance", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "accountant")
  try {
    const a = await invoiced(add, manager)
    const ref = "P-" + unique(),
      d = dialog(p)
    const text = [
      "付款人：" + a.party,
      "付款日期：" + day(),
      "付款参考：" + ref,
      "付款金额：CAD 31.15",
      "账单 " + a.ref + " 31.15",
    ].join("\n")
    await p.goto("/studio")
    await button(p, "导入来件").click()
    await d.getByLabel("或粘贴来件原文").fill(text)
    await button(d, "读取并核对").click()
    await expect(d).toContainText("建议办理 · 客户报付")
    await d.getByRole("checkbox").check()
    await button(d, "核对付款明细").click()
    await expect(field(d, "reference")).toHaveValue(ref)
    await button(d, "上一步").click()
    await expect(d.locator(".in-content")).toContainText(ref)
    await button(d, "核对付款明细").click()
    await fill(d, { evidence: "核对原始付款通知与账单号" })
    await button(d, "核对分配").click()
    await d.getByRole("checkbox").check()
    await save(p, "登记待核通知")
    await expect(p).toHaveURL(/receipts\/\d+$/)
    await expect(p.locator(".rm-capture")).toContainText("核对原始付款通知与账单号")
    const notice = await currentRecord(p, new URL(p.url()).pathname)
    expect(notice.state).toBe("pending")
    expect(notice.capture.plan.adopted.reference).toBe(ref)
    expect((await currentRecord(p, "/bills/" + a.bill.id)).balance).toBe("145.81")
  } finally {
    await manager.close()
  }
})
test("home intake keeps typed work separate from a dropped source and its negated notice", async ({
  page: p,
  add,
}) => {
  expect(add).toBeTruthy()
  await p.goto("/")
  await p.setViewportSize({ width: 360, height: 800 })
  await fit(p)
  const original = "请列出本周空运待签收的单票"
  await field(p, "instruction").fill(original)
  await button(p, "导入来件").click()
  const d = dialog(p)
  await expect(d.getByLabel("或粘贴来件原文")).toHaveValue(original)
  await button(d, "取消").click()
  const data = await p.evaluateHandle(() => {
    const t = new DataTransfer()
    t.items.add(
      new File(["Airline update\nNo change to flight DO771."], "notice.txt", { type: "text/plain" }),
    )
    return t
  })
  await field(p, "instruction").dispatchEvent("drop", { dataTransfer: data })
  await expect(d).toContainText("notice.txt")
  await button(d, "读取并核对").click()
  await expect(d.locator(".in-content")).toContainText("No change to flight DO771.")
  await expect(d).not.toContainText(original)
  await expect(d.locator(".in-warnings")).toContainText("否定")
  await expect(d.locator(".in-marks")).toContainText("需核实的表述")
  await expect(d.locator('input[type="radio"]:checked')).toHaveCount(0)
  await within(p)
  await p.keyboard.press("Escape")
  await expect(d).not.toBeVisible()
  await expect(field(p, "instruction")).toHaveValue(original)
  await fit(p)
  await data.dispose()
  await field(p, "instruction").fill("")
  await button(p, "导入来件").click()
  await button(d, "同一票有多份委托资料").click()
  await expect(field(d, "file")).toHaveAttribute("multiple", "")
  const id = unique()
  await field(d, "file").setInputFiles([
    { name: "packing.csv", mimeType: "text/csv", buffer: Buffer.from("件数,23\n毛重,121 kg") },
    { name: "contact.txt", mimeType: "text/plain", buffer: Buffer.from("Shipper: Lumen Paper " + id) },
  ])
  await within(p)
  await save(p, "保存")
  await expect(field(p, "packages")).toHaveValue("23")
  const files = p.locator(".attachment-evidence")
  await expect(files).toHaveCount(2)
  await expect(files.filter({ hasText: "packing.csv" })).toHaveCount(1)
  const contact = files.filter({ hasText: "contact.txt" })
  await button(contact, "查看").click()
  await expect(contact.locator(".raw-text")).toContainText("Lumen Paper " + id)
  await fit(p)
})
test("manager traces intake adoption and an override from a bilingual answer to the registered enquiry", async ({
  browser,
  add,
}) => {
  const p = await colleague(browser, add, "manager")
  try {
    const ref = unique(),
      d = dialog(p)
    let last = "",
      number = ""
    for (const override of [false, true]) {
      await p.goto("/studio")
      await button(p, "导入来件").click()
      const source = override
        ? "Flight delayed NT218\nAdditional reference " + ref
        : "Please quote 20 cartons PVG to FRA " + ref
      await d.getByLabel("或粘贴来件原文").fill(source)
      await button(d, "读取并核对").click()
      if (override) {
        await expect(d).toContainText("建议办理 · 空运承运通知")
        await d.getByRole("radio", { name: /客户委托/ }).check()
        await d.getByLabel("选择依据").fill("New enquiry with an attached airline notice")
      }
      await d.getByLabel("委托主题").fill("补充询价 " + ref)
      await d.getByRole("checkbox").check()
      await save(p, "登记并继续")
      await expect(p).toHaveURL(/inbox\/\d+$/)
      last = new URL(p.url()).pathname
      number = (await currentRecord(p, last)).number
    }
    await p.goto("/studio")
    await p.setViewportSize({ width: 375, height: 812 })
    await fit(p)
    await p.getByRole("link", { name: "收件分办", exact: true }).click()
    await expect(p.locator(".mt-kpis")).toContainText("分办建议采纳率")
    await fit(p)
    await button(p, "追问报表").click()
    const box = d.getByLabel("业务问题"),
      messages = d.locator(".answer-basis")
    await box.fill("我经办的分办建议采纳率按办理用途")
    await box.press("Enter")
    await expect(messages).toHaveCount(1)
    await expect(d.locator(".answer .prose").last()).toContainText("50.00%")
    await box.fill("Intake overrides by suggested workflow")
    await box.press("Enter")
    await expect(messages).toHaveCount(2)
    await expect(messages.last()).toContainText(number)
    await expect(messages.last()).not.toContainText("New enquiry with")
    await messages.last().getByRole("link", { name: "打开报表", exact: true }).click()
    const rows = p.locator(".mt-records tbody tr")
    await expect(p.getByLabel("分组维度")).toHaveValue("intake_hint")
    await p.getByLabel("指标贡献").selectOption("positive")
    await expect(rows).toHaveCount(1)
    await expect(rows).toContainText("空运通知")
    await button(rows, "核对").click()
    await expect(d).toContainText("人工改选")
    await expect(d).toContainText("委托待核")
    await expect(d).not.toContainText(ref)
    await within(p)
    await d.getByRole("link", { name: "打开原始单据" }).click()
    await expect(p).toHaveURL(new RegExp(last + "$"))
    await expect(p.locator("main")).toContainText(ref)
  } finally {
    await p.close()
  }
})
