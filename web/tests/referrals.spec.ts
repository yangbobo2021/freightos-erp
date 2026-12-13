// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, button, dialog, field, fit, open, save, unique, colleague, peerAccess } from "./support"

test("Hand an unpriced air enquiry from operations to pricing, return and retry, then confirm a private draft", async ({
  page,
  add,
  browser,
}) => {
  const firm = await add("customers", { name: "华北 " + unique() })
  const lane = {
    mode: "air",
    direction: "export",
    origin: "CNPVG",
    destination: "USORD",
    category: "general",
    equipment: "LOOSE",
  }
  const mail = await add("inbox", { subject: "出运 " + unique(), body: "Air freight export PVG to ORD" })
  await add(
    "inbox/" + mail.id + "/review",
    {
      fields: { ...lane, goods: "服装", weight: "150", volume: "1.2", quantity: "1", packages: "12" },
      customer: firm.id,
    },
    mail.version,
  )
  const carrier = "Transit " + unique()
  await add("rates", {
    ...lane,
    carrier,
    currency: "USD",
    sell: "3.10",
    buy: "2.79",
    valid_from: day(),
    valid_until: day(18),
    basis: "chargeable",
    increment: "0.5",
    transit_days: 2,
  })
  const pricing = await colleague(browser, add, "pricing")
  const ops = await colleague(browser, add, "ops")
  try {
    const use = await peerAccess(ops)
    const packet = await use("briefs", { source: mail.id })
    const who = (await (await pricing.request.get("/api/session/")).json()).user.username
    const path = "/studio/" + packet.id
    await ops.goto(path)
    const route = async () => {
      await open(ops, "移交方案", { reason: "请按原委托核对快线" })
      const list = field(dialog(ops), "recipient")
      const id = await list.locator("option").filter({ hasText: who }).getAttribute("value")
      expect(id).toBeTruthy()
      await list.selectOption(id!)
      await save(ops, "移交方案")
      await expect(ops.locator(".plan-transfer").first()).toContainText(who)
      await expect(button(ops, "建立跟进任务")).toHaveCount(0)
      await pricing.goto("/decisions?scope=review&q=" + packet.number)
      await expect(pricing.locator(".agenda-detail")).toContainText("委托待定价")
      await pricing.locator(".agenda-detail .primary").click()
      await expect(pricing).toHaveURL(path)
    }
    await route()
    await open(pricing, "退回移交", { reason: "请确认是否机场交货" })
    await save(pricing, "退回移交")
    await pricing.waitForURL("**/decisions")
    await ops.reload()
    await ops.locator(".plan-referral summary").click()
    await expect(ops.locator(".plan-transfer").last()).toContainText("请确认是否机场交货")
    await route()
    await open(pricing, "核实并比价", { reason: "按机场至机场服务比价，已核对原件" })
    await dialog(pricing).getByRole("checkbox").check()
    await save(pricing, "核实并比价")
    await expect(pricing).not.toHaveURL(path)
    await expect(pricing.locator(".offer-option").filter({ hasText: carrier })).toBeVisible()
    await button(pricing, "生成待审报价").click()
    await save(pricing)
    await expect(pricing.locator('a[href^="/quotes/"].primary')).toContainText("待审批")
    await ops.setViewportSize({ width: 390, height: 844 })
    await ops.reload()
    await ops.locator(".plan-referral summary").click()
    await expect(ops.locator(".plan-transfer").first()).toContainText("已生成定价方案")
    await expect(ops.locator("main")).not.toContainText(carrier)
    await expect(ops.locator('a[href^="/quotes/"]')).toHaveCount(0)
    await expect(ops.getByRole("link", { name: "查看修订版" })).toHaveCount(0)
    await fit(ops)
    await page.goto(path)
    await page.getByRole("link", { name: "查看修订版" }).click()
    await expect(page.locator(".plan-state")).toHaveText("已执行")
  } finally {
    await ops.close()
    await pricing.close()
  }
})
