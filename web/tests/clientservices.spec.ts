// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  button,
  link,
  open,
  test,
  unique,
  save,
  fit,
  fill,
  field,
  dialog,
  currentRecord,
  colleague,
  lookup,
} from "./support"
import { day } from "../src/labels"
import { house, portal } from "./client"
import { hour } from "./river"

test("customer accepts additional work, disputes completion and confirms a corrected outcome before billing", async ({
  page: p,
  browser,
  add,
}) => {
  const { customer, job, identity } = await house(add)
  const supplier = "Bay Supply " + unique()
  await add("customers", { name: supplier })
  const manager = await colleague(browser, add, "manager")
  const g = await portal(browser, add, customer.id, ["track", "service", "extras"], [job.id])
  try {
    await g.setViewportSize({ width: 375, height: 800 })
    await link(g, job.number).click()
    await link(g, "本票服务").click()
    await open(g, "申请服务", {
      reference: "SR-" + identity,
      subject: "复核外箱",
      request: "请清点并回报件数",
      due_on: day(2),
    })
    await field(dialog(g), "kind").selectOption("extra")
    await save(g, "提交申请")
    await expect(g.locator(".cm-result")).toHaveText("待受理")
    const path = "/work/service-cases/" + new URL(g.url()).pathname.split("/").pop()
    await p.goto(path)
    await open(p, "请求补件", { evidence: "请确认清点地点", due_on: day(2) })
    await save(p)
    await button(g, "刷新").click()
    await expect(g.locator(".cb-response")).toContainText("清点地点")
    await open(g, "回复补充", { note: "请在目的港拆箱后清点" })
    await save(g, "提交")
    await expect(g.locator(".cm-result")).toHaveText("待受理")
    await p.reload()
    await expect(p.locator("main")).toContainText("拆箱后清点")
    await open(p, "交销售核价", { evidence: "客户明确要求" })
    await save(p)
    await open(p, "提交服务报价", { scope: "到港清点外箱", expiry: day(1), evidence: "CONFIDENTIAL" })
    await button(dialog(p), "添加行").click()
    await fill(dialog(p), { "costs-0-item": "外箱清点", "costs-0-sell": "160", "costs-0-buy": "90" })
    await lookup(p, "costs-0-provider", supplier)
    await save(p)
    await manager.goto(path)
    await open(manager, "复核服务报价", { evidence: "Verified" })
    await field(dialog(manager), "decision").selectOption("approve")
    await save(manager)
    await p.reload()
    await open(p, "发布追加报价", { evidence: "Approved for portal" })
    await save(p)
    await button(g, "刷新").click()
    await expect(g.locator(".cs-price")).toContainText("USD 160.00")
    await expect(g.locator("main")).not.toContainText("CONFIDENTIAL")
    await expect(g.locator("main")).not.toContainText("90.00")
    await expect(g.locator("main")).not.toContainText(supplier)
    await fit(g)
    await open(g, "接受追加报价", { note: "Approved by buyer" })
    await save(g, "提交")
    await expect(g.locator(".cs-case .cm-result")).toHaveText("待安排")
    const complete = async (message: string) => {
      await p.reload()
      await open(p, "安排办理", { due_on: day(1), evidence: "清点" })
      await lookup(p, "operator", "lin.test")
      await save(p)
      await open(p, "登记办理结果", { at: hour(8), message, evidence: "PRIVATE PROOF" })
      await save(p)
      await expect(p.locator("h1 .badge")).toContainText("待验收")
      await button(g, "刷新").click()
      await expect(g.locator(".cb-response")).toContainText(message)
      await expect(g.locator("main")).not.toContainText("PRIVATE PROOF")
    }
    await complete("已清点")
    await open(g, "提出异议", { note: "请补充实际箱数" })
    await save(g, "提交")
    await expect(g.locator(".cs-case .cm-result")).toHaveText("返工中")
    expect((await currentRecord(p, path)).content.extra.charges).toHaveLength(0)
    await complete("实际收到 120 箱")
    await open(g, "确认验收", { note: "验收完成" })
    await save(g, "提交")
    await expect(g.locator(".cs-case .cm-result")).toContainText("已验收待复核")
    expect((await currentRecord(p, path)).content.extra.charges).toHaveLength(0)
    await manager.goto(path)
    await open(manager, "复核门户验收", { evidence: "Matched with delivery receipt" })
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText("已完成")
    expect((await currentRecord(manager, path)).content.extra.charges).toHaveLength(2)
    await button(g, "刷新").click()
    await expect(g.locator(".cs-case .cm-result")).toHaveText("已完成")
    await fit(g)
  } finally {
    await g.close()
    await manager.close()
  }
})
