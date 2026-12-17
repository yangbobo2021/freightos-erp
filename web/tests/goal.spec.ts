// SPDX-FileCopyrightText: 2026 yangbobo2021
import { day } from "../src/labels"
import { expect } from "@playwright/test"
import { test, button, field, dialog, currentRecord, unique, fit, colleague } from "./support"

test("Keep the pasted enquiry intact from the dashboard to the plan and explain any reference override", async ({
  page: p,
  add,
}) => {
  const c = await add("customers", { name: "Ivy " + unique() })
  const j = await add("shipments", {
    mode: "air",
    direction: "export",
    origin: "CNPVG",
    destination: "DEFRA",
    customer: c.id,
    quantity: 1,
    equipment: "LOOSE",
  })
  const raw =
    "空运出口 PVG → FRA 普货 1 x LOOSE\n品名：样品\n毛重 180 kg，体积 1.501 CBM\n参考 " + j.number
  await p.goto("/")
  await p.setViewportSize({ width: 375, height: 780 })
  const input = field(p, "instruction")
  await input.fill(raw)
  await expect(input).toHaveValue(raw)
  const select = p.getByLabel("处理方式", { exact: true })
  await expect(select.locator("option:checked")).toContainText("查询运输")
  await select.selectOption("mail")
  await expect(p.locator(".goal-hint")).toContainText("仅作为委托内容")
  await fit(p)
  await button(p.locator(".plan-box"), "生成方案").click()
  await expect(p).toHaveURL(/studio\/\d+$/)
  const record = await currentRecord(p, "/briefs/" + p.url().split("/").pop())
  expect(record.instruction).toBe(raw)
  expect(record.kind).toBe("quote")
  expect(record.brief.facts.goods).toBe("样品")
  expect(record.brief.facts.weight).toBe("180")
  expect(record.shipment).toBeNull()
  expect(record.inputs.as_enquiry).toBe(true)
  await fit(p)
})

test("Read a house, ask for a report and handle long input without creating a plan", async ({
  page: p,
  add,
}) => {
  const c = await add("customers", { name: "Juniper " + unique() })
  const hbl = "HA-" + unique()
  const j = await add("shipments", {
    mode: "air",
    direction: "export",
    origin: "CNPVG",
    destination: "DEFRA",
    customer: c.id,
    quantity: 1,
    equipment: "LOOSE",
    hbl,
  })
  const before = (await currentRecord(p, "/briefs")).count
  await p.goto("/")
  const input = field(p, "instruction")
  await input.fill("HAWB " + hbl)
  await expect(p.locator(".goal-hint")).toContainText("仅查询")
  await input.press("Enter")
  await expect(dialog(p).locator(".answer-basis")).toContainText(j.number)
  await p.keyboard.press("Escape")
  await expect(dialog(p)).toHaveCount(0)
  await input.fill("本月票量按运输方式")
  await button(p.locator(".plan-box"), "查询").click()
  await expect(dialog(p).locator(".answer-basis code")).toBeVisible()
  await p.keyboard.press("Escape")
  await input.fill("A".repeat(12001))
  await expect(input).toHaveValue("A".repeat(12001))
  await expect(p.locator(".plan-box")).toContainText("未截断或提交")
  await expect(button(p.locator(".plan-box"), "生成方案")).toBeDisabled()
  expect((await currentRecord(p, "/briefs")).count).toBe(before)
  await fit(p)
})

test("Resolve duplicate captions and ask by visible groups from the homepage without preparing an enquiry", async ({
  add,
  browser,
}) => {
  const p = await colleague(browser, add, "manager")
  try {
    const before = (await currentRecord(p, "/briefs")).count
    await p.goto("/")
    const input = field(p, "instruction")
    const method = p.getByLabel("处理方式", { exact: true }).locator("option:checked")
    for (const text of [
      "净现金流",
      "按目的国分组",
      "On-time departures",
      "Net cash inflow",
      "航司与航班 · 批次起飞准点率",
    ]) {
      await input.fill(text)
      await expect(method).toContainText("查询业务")
    }
    await input.fill("海运订舱 CNSHA → NLRTM\n货名：展示品\n预付款 30%")
    await expect(method).toContainText("委托方案")
    await input.fill('Measure "On-time departures"')
    await expect(method).toContainText("查询业务")
    await input.press("Enter")
    const chat = dialog(p)
    await expect(chat).toContainText("多个报表都有这个指标")
    await expect(chat.locator(".answer-basis code")).toHaveCount(0)
    await button(chat, "航司与航班 · 批次起飞准点率").click()
    await expect(chat.locator(".answer-basis code")).toHaveCount(1)
    const box = chat.getByLabel("业务问题")
    await box.fill("按机型")
    await box.press("Enter")
    await expect(chat.locator(".answer-basis code")).toHaveCount(2)
    await expect(chat.locator(".answer-basis").last()).toContainText("批次起飞准点率 · 机型")
    expect((await currentRecord(p, "/briefs")).count).toBe(before)
  } finally {
    await p.close()
  }
})

test("service references stay in local queries on the dashboard and lead back to the right case", async ({
  add,
  browser,
}) => {
  const p = await colleague(browser, add, "manager")
  try {
    const customer = await add("customers", { name: "Freight inquiry " + unique() })
    const job = await add("shipments", {
      customer: customer.id,
      mode: "air",
      direction: "import",
      origin: "CNPVG",
      destination: "DEFRA",
      quantity: 1,
      equipment: "LOOSE",
    })
    const record = await add("work/service-cases/0/new", {
      shipment: job.id,
      kind: "information",
      channel: "phone",
      reference: "INT-" + unique(),
      contact: "Private person",
      subject: "Missing details",
      request: "PRIVATE PACKING NOTES",
      due_on: day(1),
    })
    const number = (await currentRecord(p, record.link)).heading
    expect(number).toMatch(/^SR\d+$/)
    const before = (await currentRecord(p, "/briefs")).count
    await p.goto("/")
    await p.setViewportSize({ width: 390, height: 825 })
    const input = field(p, "instruction"),
      select = p.getByLabel("处理方式", { exact: true })
    await input.fill(number)
    await expect(select.locator("option:checked")).toContainText("核对工单与补件")
    await expect(select.locator('option[value="work"]')).toHaveCount(0)
    await button(p.locator(".plan-box"), "查询").click()
    const chat = dialog(p)
    await expect(chat.locator(".answer-basis")).toContainText("待受理")
    await expect(chat).not.toContainText("PRIVATE PACKING NOTES")
    await button(chat, "这票所有工单和补件").click()
    await expect(chat.locator(".prose").last()).toContainText("有 1 项待跟进")
    await button(chat, "追问 " + number).click()
    await expect(chat.locator(".answer-basis").last()).toContainText("工单跟进日")
    await fit(p)
    await p.keyboard.press("Escape")
    await button(p, "个人菜单").click()
    await button(p, "English").click()
    await input.fill(job.number + " Who is handling customer requests?")
    await input.press("Enter")
    await expect(chat.locator(".answer-basis")).toContainText(number)
    await expect(chat.locator(".answer-basis")).toContainText("Dispatcher")
    await expect(chat.locator(".answer-basis")).toContainText("Assign by")
    await chat.getByRole("link", { name: "Check intake", exact: true }).click()
    await expect(p).toHaveURL(new RegExp(record.link + "$"))
    await expect(p.locator("h1")).toContainText(number)
    expect((await currentRecord(p, "/briefs")).count).toBe(before)
  } finally {
    await p.close()
  }
})
