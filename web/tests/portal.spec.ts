// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, dialog, save, fit, field, fill, unique, link } from "./support"
import { day } from "../src/labels"

test("invite a named customer for a selected shipment, verify identity and revoke live access", async ({
  page: p,
  add,
  browser,
}) => {
  const id = unique()
  const c = await add("customers", { name: "Interval Lights " + id })
  const j = await add("shipments", {
    origin: "CNSHA",
    destination: "DEHAM",
    customer: c.id,
    equipment: "LCL",
    quantity: 1,
    goods: "Lamps",
  })
  const username = "external." + id.toLowerCase() + "@example.org"
  const display = "Sky " + id
  const guest = await browser.newPage({ viewport: { width: 375, height: 760 } })
  try {
    await p.goto("/customers/" + c.id)
    await link(p, "客户门户授权").click()
    await button(p, "邀请客户").click()
    await fill(dialog(p), { contact: display, username, evidence: "Authorization file " + id })
    await expect(field(dialog(p), "scope")).toHaveValue("selected")
    await expect(field(dialog(p), "can_billing")).toHaveCount(0)
    await field(dialog(p), "can_documents").check()
    await p.locator(".grant-pick").getByRole("button").filter({ hasText: j.number }).click()
    await button(dialog(p), "创建邀请").click()
    const invite = await field(dialog(p), "invite").inputValue()
    expect(invite).toContain("/client/#client=")
    await button(dialog(p), "完成").click()
    await guest.goto(invite)
    await expect(guest.locator("h1")).toHaveText("开通客户门户")
    await fill(guest, { username, name: display, password: "Portview-Sample-" + unique() })
    await button(guest, "接受邀请").click()
    await expect(guest.locator("h1")).toHaveText("等待货代核实身份")
    await fit(guest)
    const row = p.locator(".grant-list button").filter({ hasText: display })
    await button(p, "刷新状态").click()
    await expect(row).toContainText("待核实身份")
    await row.click()
    await button(dialog(p), "核实身份").click()
    await fill(dialog(p), { evidence: "Verified via registered phone" })
    await save(p, "确认身份并开通")
    await expect(row).toContainText("已开通")
    if (await button(guest, "刷新授权").isVisible()) await button(guest, "刷新授权").click()
    await link(guest, "我的授权").click()
    await expect(guest.locator(".portal-ok")).toContainText("身份已核实")
    await expect(guest.locator(".portal-sheet")).toContainText("单证交接")
    await expect(guest.locator(".portal-sheet")).not.toContainText("账单核对")
    await expect(guest.locator(".portal-sheet")).toContainText(day(90))
    await expect(guest.locator(".workspace-button")).toHaveCount(0)
    await fit(guest)
    await row.click()
    await button(dialog(p), "调整授权").click()
    await field(dialog(p), "scope").selectOption("account")
    await field(dialog(p), "can_documents").uncheck()
    await field(dialog(p), "can_track").uncheck()
    await field(dialog(p), "can_billing").check()
    await fill(dialog(p), { evidence: "New billing responsibility" })
    await save(p, "调整授权")
    await expect(row).toContainText("账单核对")
    await guest.reload()
    await expect(guest.locator(".portal-sheet")).toContainText("账单核对")
    await expect(guest.locator(".portal-sheet")).not.toContainText("单证交接")
    await row.click()
    await button(dialog(p), "收回授权").click()
    await fill(dialog(p), { evidence: "End of mandate" })
    await save(p, "收回授权")
    await expect(row).toContainText("已收回")
    await guest.reload()
    await expect(guest.locator(".portal-wait")).toContainText("没有可用的客户授权")
    await fit(guest)
  } finally {
    await guest.close()
  }
})
