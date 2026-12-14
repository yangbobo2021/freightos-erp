// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  button,
  dialog,
  fill,
  link,
  printedPage,
  save,
  field,
  fit,
  test,
  unique,
  type Add,
} from "./support"
import { day } from "../src/labels"

async function direct(add: Add, prefix: string, pieces: number) {
  const customer = await add("customers", { name: "Riverside " + unique() })
  const lane = { origin: "CNPVG", destination: "DEFRA", mode: "air" }
  const c = await add("consols", {
    ...lane,
    carrier: "Pine Air",
    vessel: "A330",
    voyage: "PN309",
    etd: day(4),
    eta: day(5),
    mbl: prefix + "-12345675",
  })
  const qty = { weight: "410", volume: "1.2" }
  const job = await add("shipments", {
    ...lane,
    ...qty,
    consol: c.id,
    customer: customer.id,
    quantity: 1,
    equipment: "LOOSE",
    goods: "Textiles",
    direct: true,
    packages: pieces,
    shipper: "Moda & Co.",
    consignee: "Konrad & Co.",
  })
  const file = await add("work/air-files/0/new", {
    ...qty,
    consol: c.id,
    pieces,
    origin_agent: "Yard",
    destination_agent: "Linden",
    prealert: unique(),
  })
  return { file, job }
}

test("print consecutive labels and reprint an individual piece from a direct master", async ({
  page: p,
  add,
}) => {
  const { file, job } = await direct(add, "763", 202)
  await p.goto(file.link)
  await button(p, "单据与打印").click()
  await expect(p.locator(".work-print")).toContainText("Moda & Co.")
  const docs = p.getByLabel("选择单据")
  await expect(docs.locator("option")).toHaveCount(3)
  await docs.selectOption({ label: "货物标签 · 763-12345675" })
  const labels = p.locator(".work-labels section")
  await expect(labels).toHaveCount(200)
  await expect(labels.last().getByRole("img")).toHaveAttribute("aria-label", job.number + "-00200")
  await button(p, "下一批标签").click()
  await expect(labels).toHaveCount(2)
  const code = job.number + "-00201"
  await expect(labels.first().getByRole("img")).toHaveAttribute("aria-label", code)
  await expect(labels.last()).toContainText("202 / 202")
  await expect(button(p, "下一批标签")).toBeDisabled()
  await p.setViewportSize({ width: 375, height: 812 })
  await fit(p)
  await field(p, "to").fill("201")
  await expect(labels).toHaveCount(1)
  await expect(labels.first().getByRole("img")).toHaveAttribute("aria-label", code)
  await button(p, "上一批标签").click()
  await expect(labels).toHaveCount(200)
  await field(p, "to").fill("201")
  await expect(button(p, "打印")).toBeDisabled()
  await expect(labels).toHaveCount(0)
  await button(p, "重置范围").click()
  await expect(labels).toHaveCount(200)
})
test("review a direct receivable, isolate costs from printed copies and retain withdrawn editions", async ({
  page: p,
  add,
}) => {
  const { file, job } = await direct(add, "764", 70)
  const base = { shipment: job.id, currency: "USD", item: "Air freight" }
  await add("charges", { ...base, party: "Carrier costs", amount: "550.55", direction: "AP" })
  await add("charges", { ...base, party: "Sales contact", amount: "900.00", direction: "AR" })
  await p.goto(file.link)
  await link(p, "运单费用核对").click()
  await expect(p.locator(".ac-charge")).toContainText("550.55")
  await field(p, "scope").selectOption("direct")
  await expect(p.locator(".ac-charge")).toContainText("900.00")
  await expect(p.locator(".ac-desk")).not.toContainText("550.55")
  await button(p, "勾选同币种空运费").click()
  await fill(p, { kg: "420", rate: "2", valuation: "0.50", tax: "3.25" })
  await field(p, "payment").selectOption("prepaid")
  await field(p, "tax_payment").selectOption("prepaid")
  await button(p, "添加其他费用").click()
  await fill(p, { "item-0": "Warehouse fee", "amount-0": "16.50" })
  await field(p, "payee-0").selectOption("agent")
  await field(p, "others_payment").selectOption("collect")
  await p.setViewportSize({ width: 375, height: 812 })
  await fit(p)
  await button(p, "预览费用差异").click()
  await expect(p.locator(".ac-split")).toContainText("860.25")
  await expect(p.locator(".ac-compare .ac-delta")).toContainText("-39.75")
  await expect(p.locator(".ac-split")).toContainText("843.75")
  await expect(p.locator(".ac-split")).toContainText("16.50")
  await fit(p)
  await fill(p, { evidence: "CONF-998", explanation: "Handle internal margin separately" })
  await button(p, "保存核对件").click()
  await expect(p.locator(".ac-summary")).toContainText("依据相符")
  await p.reload()
  await expect(p.locator(".ac-desk .work-facts").first()).toHaveCSS("display", "grid")
  await fit(p)
  await button(p, "预览核对件").click()
  await p.getByLabel("打印语言").selectOption("en")
  await expect(p.locator(".work-print")).toContainText("Direct receivable")
  await fit(p)
  const bytes = await printedPage(p)
  for (const word of [
    "764-12345675",
    "Warehouse fee",
    "860.25",
    "16.50",
    "843.75",
    "Sources current",
    "v1",
  ])
    expect(bytes).toContain(word)
  expect(bytes).not.toMatch(/550.55|900.00|39.75|CONF-998|margin|Carrier costs|核对件/)
  await button(p, "返回核对").click()
  await add("charges", {
    ...base,
    item: "Storage",
    party: "Sales contact",
    amount: "20",
    direction: "AR",
  })
  await button(p, "刷新").click()
  await expect(p.locator(".ac-summary")).toContainText("依据已变")
  await button(p, "重新核对").click()
  await expect(field(p, "kg")).toHaveValue("420")
  await field(p, "rate").fill("2.01")
  await button(p, "预览费用差异").click()
  await fill(p, { evidence: "CONF-999", explanation: "Updated carrier form" })
  await button(p, "保存核对件").click()
  await expect(p.locator(".ac-version")).toHaveCount(2)
  await button(p, "撤回核对件").click()
  await field(dialog(p), "reason").fill("Replaced instructions")
  await save(p, "确认撤回")
  await expect(p.locator(".ac-summary")).toContainText("Replaced instructions")
  await p.locator(".ac-version").last().click()
  await expect(p.locator(".ac-summary")).toContainText("历史版本")
  await button(p, "预览核对件").click()
  await p.getByLabel("打印语言").selectOption("en")
  await expect(p.locator(".work-print")).toContainText("Superseded")
})

test("recover an air charge edit after someone adds a fee, reselect costs and isolate currency changes", async ({
  page: p,
  add,
}) => {
  const { file, job } = await direct(add, "765", 15)
  const fee = {
    shipment: job.id,
    party: "Pine Air",
    currency: "USD",
    item: "Air freight",
    amount: "1050",
    direction: "AP",
  }
  await add("charges", fee)
  await p.goto("/air-charges/" + file.id)
  await fill(p, { kg: "420", rate: "2.5" })
  await field(p, "payment").selectOption("prepaid")
  await button(p, "勾选同币种空运费").click()
  await button(p, "预览费用差异").click()
  await expect(p.locator(".ac-ok")).toContainText("已选金额相符")
  await fill(p, { evidence: "AP CHECK" })
  await add("charges", { ...fee, item: "Notice fee", amount: "3" })
  await button(p, "保存核对件").click()
  await button(p, "更新依据").click()
  await button(p, "重新选取费用").click()
  await expect(field(p, "kg")).toHaveValue("420")
  await expect(field(p, "rate")).toHaveValue("2.5")
  await expect(p.locator(".ac-charge")).toHaveCount(2)
  await expect(p.locator(".ac-charge.selected")).toHaveCount(0)
  await button(p, "勾选同币种空运费").click()
  await expect(p.locator(".ac-charge.selected")).toHaveCount(1)
  await field(p, "currency").selectOption("JPY")
  await expect(field(p, "rate")).toHaveValue("")
  await expect(p.locator(".ac-charge.selected")).toHaveCount(0)
  await expect(p.locator(".ac-charge input").first()).toBeDisabled()
  await expect(p.locator(".ac-warn")).toBeVisible()
})
