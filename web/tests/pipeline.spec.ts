// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  dialog,
  fill,
  open,
  save,
  button,
  field,
  link,
  fit,
  currentRecord,
  unique,
} from "./support"
import { day } from "../src/labels"

test("qualify an opportunity and follow an air quote through approval into a shipment", async ({
  page: p,
  add,
}) => {
  const name = "江浙纸业 " + unique(),
    title = "浦东到法兰克福 " + unique()
  const customer = await add("customers", { name })
  await p.goto("/customers/" + customer.id)
  await link(p, "新建销售机会").click()
  await fill(dialog(p), {
    title,
    source: "贸易部邮件",
    requirement: "普通纸样品，仓库到机场",
    commitment: "上门前需联系仓库",
    next_step: "确认可用航班",
  })
  await field(dialog(p), "mode").selectOption("air")
  await save(p, "创建机会")
  await expect(p.getByRole("heading", { name: new RegExp(title) })).toBeVisible()
  const url = new URL(p.url()).pathname
  await open(p, "核实需求", { evidence: "已确认重量及体积", next_step: "提供两家航司的方案" })
  await save(p, "保存")
  await expect(p.locator(".op-action")).toContainText("两家航司")
  await open(p, "新建报价", {
    origin: "CNPVG",
    destination: "DEFRA",
    carrier: "East Air",
    weight: "45",
    volume: "0.15",
    buy: "3.20",
    sell: "4.00",
    goods: "Paper",
  })
  await expect(field(dialog(p), "mode")).toHaveValue("air")
  await save(p, "保存")
  await expect(p.getByText("上门前需联系仓库", { exact: false }).first()).toBeVisible()
  await open(p, "批准报价")
  await save(p)
  await open(p, "确认成交并转单", { evidence: "采购确认邮件" })
  await save(p)
  await expect(p).toHaveURL(/shipments\/[0-9]+/)
  const job = Number(new URL(p.url()).pathname.split("/").at(-1))
  await p.goto(url)
  await expect(p.locator(".op-action")).toContainText("采购确认邮件")
  await expect(p.locator(".op-action a")).toHaveAttribute("href", "/shipments/" + job)
  await expect(p.locator(".op-bid")).toContainText("USD 36.00")
  expect((await currentRecord(p, url)).shipment).toBe(job)
  await p.setViewportSize({ width: 375, height: 780 })
  await fit(p)
  await button(p, "个人菜单").click()
  await button(p, "English").click()
  await expect(p.locator(".op-bid")).toContainText("Sell total")
  await fit(p)
})

test("record a lost customer decision and reopen without reviving a void offer", async ({
  page: p,
  add,
}) => {
  const name = "Aster " + unique()
  const customer = await add("customers", { name })
  const offer = await add("quotes", {
    customer: customer.id,
    origin: "CNSHA",
    destination: "BEANR",
    equipment: "40HQ",
    quantity: 2,
    carrier: "Portwest",
    buy: "400",
    sell: "480",
    currency: "USD",
    valid_until: day(4),
  })
  await p.goto("/pipeline")
  await open(p, "新建销售机会", {
    title: name,
    source: "回访",
    requirement: "周班海运",
    next_step: "报价",
  })
  await dialog(p).locator(".lookup-value button").first().click()
  await dialog(p).locator(".picker input").fill(name)
  await dialog(p).locator(".picker button").filter({ hasText: name }).click()
  await save(p, "创建机会")
  await open(p, "关联已有报价")
  await dialog(p).getByRole("radio").check()
  await save(p, "保存")
  await expect(p.locator(".op-bid")).toContainText(offer.number)
  await open(p, "记录流失", { evidence: "客户取消计划" })
  await field(dialog(p), "reason").selectOption("postponed")
  await expect(dialog(p)).toContainText(offer.number)
  await save(p, "记录流失")
  await open(p, "重新跟进", { evidence: "客户提出新的需求" })
  await save(p, "保存")
  await expect(p.locator(".op-activity").filter({ hasText: "客户取消计划" })).toContainText("计划搁置")
  expect((await currentRecord(p, "/quotes/" + offer.id)).state).toEqual("void")
  await p.setViewportSize({ width: 375, height: 780 })
  await p.goto("/pipeline?customer=" + customer.id)
  await expect(p.locator(".op-row")).toContainText(name)
  await button(p, "筛选").click()
  await field(p, "since").fill(day())
  await fit(p)
})
