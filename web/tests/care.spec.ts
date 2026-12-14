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
  peerAccess,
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
    await button(dialog(p), "添加行").click()
    await field(dialog(p), "costs-1-currency").selectOption("KWD")
    await fill(dialog(p), { "costs-1-item": "文件复印", "costs-1-sell": "1.125" })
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
    expect(closed.content.extra.charges).toHaveLength(3)
    const entry = manager.getByRole("region", { name: "本工单收付" })
    const code = entry.getByLabel("工单币种")
    await code.selectOption("KWD")
    await expect(entry).toContainText("1.125")
    await expect(entry).not.toContainText("240.00")
    await code.selectOption("USD")
    const ar = entry.locator('[data-side="AR"]')
    await expect(ar.locator(".cs-amount b")).toHaveText("0.00")
    await expect(ar).toContainText("240.00")
    await expect(entry.locator('[data-side="AP"]')).toContainText("170.00")
    const income = closed.content.extra.settlement.lines.find(
      (r: { currency: string; side: string }) => r.side === "AR" && r.currency === "USD",
    )
    const fee = await currentRecord(p, income.to)
    const bill = await add("bills", {
      issue_on: day(),
      due_on: day(),
      submit: true,
      evidence: "Updated amount",
      lines: [
        { amount: "251", tax: "11", reason: "Agreed invoice", version: fee.version, charge: fee.id },
      ],
    })
    const review = await peerAccess(manager)
    await review("bills/" + bill.id + "/approve", {}, bill.version)
    const issued = await currentRecord(p, income.to)
    await add(
      income.to.slice(1) + "/pay",
      { amount: "41", reference: unique(), paid_on: day() },
      issued.version,
    )
    await manager.reload()
    await code.selectOption("USD")
    await expect(ar.locator(".cs-amount b")).toHaveText("210.00")
    await expect(ar).toContainText("较确认版差额 +11.00")
    await expect(ar).toContainText("其中税额 11.00")
    await ar.locator("summary").click()
    await expect(ar.locator(".cs-fee")).toContainText("已核销 41.00")
    await expect(ar.locator(".cs-fee a").filter({ hasText: "整张账单" })).toHaveAttribute(
      "href",
      "/bills/" + bill.id,
    )
    await manager.setViewportSize({ width: 375, height: 780 })
    await fit(manager)
    await button(entry, "核对收付").click()
    await expect(dialog(manager).locator(".prose")).toContainText("未核销 210.00")
    await expect(dialog(manager).locator(".prose")).not.toContainText("KWD")
    await button(dialog(manager), "全部币种").click()
    await expect(dialog(manager).locator(".prose").last()).toContainText("1.125")
    await manager.keyboard.press("Escape")
    await link(entry, "核对工单应收").click()
    await expect(manager).toHaveURL(/f_service_case=/)
    await expect(manager.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("210.00")
    await expect(manager.locator(".mt-records")).toContainText(closed.heading)
    await fit(manager)
    await manager.goto("/charges/" + closed.content.extra.charges[0])
    await manager.getByRole("link", { name: /服务工单 ·/ }).click()
    await expect(manager).toHaveURL(new RegExp(path + "$"))
  } finally {
    await manager.close()
  }
})
