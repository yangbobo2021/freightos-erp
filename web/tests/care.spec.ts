// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  unique,
  lookup,
  link,
  button,
  fill,
  save,
  open,
  fit,
  dialog,
  field,
  colleague,
  currentRecord,
} from "./support"
import { day } from "../src/labels"
import { hour } from "./river"

test("review extra services, check the customer copy and hand work off before finance can bill", async ({
  page: p,
  add,
  browser,
}) => {
  const customer = await add("customers", { name: "Aspen " + unique() })
  const supplier = "Wharf " + unique()
  await add("customers", { name: supplier })
  const job = await add("shipments", {
    customer: customer.id,
    origin: "CNSHA",
    destination: "NLRTM",
    equipment: "40HQ",
    quantity: 1,
  })
  const manager = await colleague(browser, add, "manager")
  try {
    await p.goto("/shipments/" + job.id)
    await link(p, "服务工单").click()
    await open(p, "登记客户请求", {
      contact: "Lin",
      reference: "R" + unique(),
      subject: "货物清点",
      request: "请复核并记录外箱数量",
      due_on: day(2),
    })
    await field(dialog(p), "kind").selectOption("extra")
    await field(dialog(p), "channel").selectOption("mail")
    await save(p, "保存")
    await expect(p.locator(".work-board")).toContainText(job.number)
    const path = new URL(p.url()).pathname
    await open(p, "交销售核价", { evidence: "客户邮件" })
    await save(p)
    await open(p, "提交服务报价", { scope: "到港清点外箱", expiry: day(1), evidence: "内部报价依据" })
    await button(dialog(p), "添加行").click()
    await fill(dialog(p), { "costs-0-item": "外箱清点", "costs-0-sell": "240", "costs-0-buy": "170" })
    await lookup(p, "costs-0-provider", supplier)
    await save(p)
    await expect(p.locator("h1 .badge")).toContainText("待独立复核")
    await manager.goto(path)
    await open(manager, "复核服务报价", { evidence: "主管确认" })
    await field(dialog(manager), "decision").selectOption("approve")
    await save(manager)
    await button(manager, "单据与打印").click()
    const copy = manager.locator(".work-print")
    await expect(copy).toContainText("240.00")
    await expect(copy).not.toContainText("170.00")
    await expect(copy).not.toContainText(supplier)
    await expect(copy).not.toContainText("内部报价依据")
    await p.reload()
    await open(p, "登记报价送达", { recipient: "Lin", evidence: "已送达" })
    await save(p)
    await open(p, "登记客户选择", { revision: "1", evidence: "书面接受" })
    await field(dialog(p), "decision").selectOption("accept")
    await save(p)
    await open(p, "安排办理", { due_on: day(1), evidence: "清点外箱" })
    await lookup(p, "operator", "lin.test")
    await save(p)
    await open(p, "登记办理结果", { at: hour(8), evidence: "现场已验收 120 箱" })
    await save(p)
    const pending = await currentRecord(p, path)
    expect(pending.content.extra.charges).toHaveLength(0)
    await manager.goto(path)
    await open(manager, "核对客户验收", { evidence: "收货人回执" })
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await expect(manager.locator("h1 .badge")).toContainText("已完成")
    const closed = await currentRecord(manager, path)
    expect(closed.content.extra.charges).toHaveLength(2)
    await manager.setViewportSize({ width: 375, height: 780 })
    await fit(manager)
    await manager.goto("/charges/" + closed.content.extra.charges[0])
    await manager.getByRole("link", { name: /服务工单 ·/ }).click()
    await expect(manager).toHaveURL(new RegExp(path + "$"))
  } finally {
    await manager.close()
  }
})
