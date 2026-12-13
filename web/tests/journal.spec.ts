// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  link,
  open,
  save,
  dialog,
  fit,
  unique,
  colleague,
  peerAccess,
  currentRecord,
} from "./support"
import { day } from "../src/labels"

test("Lock a reviewed freight register then reopen it without changing the original evidence", async ({
  page: p,
  add,
  browser,
}) => {
  const id = unique(),
    name = "Settlement " + id
  const office = await add(
    "offices",
    {
      action: "company",
      name,
      code: "FR" + id,
      country: "CN",
      time_zone: "Asia/Shanghai",
      base_currency: "CNY",
    },
    (await currentRecord(p, "/offices")).current.version,
  )
  const local = await peerAccess(p, office.id)
  const manager = await colleague(browser, local, "manager")
  try {
    const party = "Worldwide Forwarding and Commercial Services " + id
    const client = await local("customers", { name: party })
    const job = await local("shipments", {
      customer: client.id,
      origin: "CNSHA",
      destination: "NLRTM",
      equipment: "20GP",
      quantity: 1,
    })
    const post = async (currency: string, amount: string, direction: string) => {
      const c = await local("charges", {
        shipment: job.id,
        party,
        amount,
        currency,
        direction,
        item: "Delivery " + currency,
      })
      await local(
        "charges/" + c.id + "/invoice",
        { invoice: "REFERENCE-" + currency + "-" + id, issue_on: day(-5), due_on: day(-1) },
        c.version,
      )
      return c
    }
    const sale = await post("JPY", "23755", "AR")
    await post("KWD", "23.516", "AP")
    await p.goto("/aging")
    await p.locator(".workspace-button").click()
    await button(p.locator(".popover"), name).click()
    await expect(p.locator(".workspace-button")).toHaveText(name)
    await p.goto("/aging")
    await link(p, "业务账与锁账").click()
    await p.getByLabel("截止业务日").fill(day(-2))
    await expect(p.locator(".jr-period")).toContainText(day(-2))
    await button(p, "核对锁账条件").click()
    const query = dialog(p).getByLabel("业务问题")
    await expect(query).toHaveValue("截至 " + day(-2) + "，可以锁账吗？")
    await query.press("Enter")
    const proof = dialog(p).getByLabel("回答依据")
    await expect(proof).toContainText("23755")
    await expect(proof).toContainText("23.516")
    await link(proof, "打开原记录").click()
    await p.getByLabel("余额币种").selectOption("KWD")
    await expect(p.locator(".jr-balance")).toContainText("23.516")
    await button(p, "供应商应付").click()
    await expect(p.locator(".jr-line")).toHaveCount(1)
    await expect(p.locator(".jr-line")).toContainText("服务成本")
    await expect(p.locator(".jr-line")).toContainText("REFERENCE-KWD")
    await button(p, "清空筛选").click()
    await p.getByLabel("查找凭证").fill("REFERENCE-JPY")
    await expect(p.getByLabel("凭证币种")).toHaveValue("")
    await expect(p.getByLabel("业务科目")).toHaveValue("")
    await expect(p.locator(".jr-line")).toHaveCount(1)
    await expect(p.locator(".jr-line")).toContainText("23,755")
    await link(p, sale.number).click()
    await expect(p).toHaveURL(new RegExp("/charges/" + sale.id))
    await p.goBack()
    await open(p, "申请锁账", { reason: "All currencies checked" })
    await expect(dialog(p)).toContainText("2 张凭证")
    await save(p, "提交申请")
    await expect(p.locator(".jr-history")).toContainText("All currencies checked")
    await expect(button(p, "批准锁账")).toHaveCount(0)
    const first = p.url()
    await manager.goto(first)
    await open(manager, "批准锁账", { reason: "Checked original vouchers" })
    await save(manager, "批准锁账")
    await expect(manager.locator(".jr-history")).toContainText("Checked original vouchers")
    await p.reload()
    await expect(p.locator(".jr-state")).toContainText("当前已锁至 " + day(-2))
    await p.setViewportSize({ width: 375, height: 812 })
    await fit(p)
    await open(p, "申请重开", { reason: "Additional handling invoice" })
    await fit(p)
    await save(p, "提交申请")
    await expect(p.locator(".jr-history")).toContainText("Additional handling invoice")
    await manager.goto(p.url())
    await open(manager, "批准重开", { reason: "New dated document" })
    await save(manager, "批准重开")
    await expect(manager.locator(".jr-state")).toContainText("本机构尚无锁定期间")
    await post("USD", "0.01", "AR")
    await p.goto(first)
    await expect(p.locator(".jr-line")).toHaveCount(2)
    await expect(p.locator(".jr-line").first()).toContainText(party)
    const issue = p.waitForEvent("download")
    await button(p, "导出整期").click()
    expect((await issue).suggestedFilename()).toMatch(/^Portfold-register-FP.*xlsx$/)
    await link(p, "查看未锁期间").click()
    await expect(p.locator(".jr-line")).toHaveCount(3)
    await button(p, "个人菜单").click()
    await button(p.locator(".popover"), "English").click()
    await link(p, "Review history").click()
    await expect(p.locator("tbody tr")).toHaveCount(2)
    await expect(p.locator("tbody tr").first()).toContainText("Reopen")
    await fit(p)
  } finally {
    await manager.close()
  }
})
