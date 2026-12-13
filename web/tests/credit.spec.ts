// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, link, dialog, open, save, field, fill, colleague, unique, fit } from "./support"

test("release one booking without exposing a customer's limit to operations", async ({
  page: p,
  add,
  browser,
}) => {
  const party = "Credit check " + unique()
  const client = await add("customers", { name: party })
  const job = await add("shipments", {
    customer: client.id,
    origin: "CNSHA",
    destination: "NLRTM",
    equipment: "20GP",
    quantity: 1,
  })
  await add("charges", {
    direction: "AR",
    shipment: job.id,
    party,
    currency: "USD",
    amount: "334.29",
    item: "Terminal service",
  })
  const peer = await colleague(browser, add, "finance")
  const ops = await colleague(browser, add, "ops")
  try {
    await p.goto("/customers/" + client.id)
    await link(p, "客户授信").click()
    await open(p, "新增授信")
    await field(dialog(p), "currency").selectOption("USD")
    await fill(dialog(p), {
      ceiling: "193.27",
      grace_days: "7",
      evidence: "Confidential limit authority",
      reason: "Account review",
    })
    await save(p, "提交复核")
    await expect(p.locator(".heading .bill-tag")).toHaveText("待复核")
    await expect(button(p, "批准申请")).toHaveCount(0)
    async function approve() {
      await peer.goto(p.url())
      await expect(peer.locator(".bill-facts")).toContainText("334.29")
      await open(peer, "批准申请", { opinion: "Checked the contract" })
      await save(peer, "批准申请")
      await expect(peer.locator(".heading .bill-tag")).toHaveText("已生效")
    }
    await approve()
    const url = "/shipments/" + job.id
    await ops.goto(url)
    await expect(ops.getByText(/请联系财务核对信用条件/)).toBeVisible()
    await expect(button(ops, "确认订舱")).toBeDisabled()
    await expect(ops.locator("body")).not.toContainText("193.27")
    await expect(ops.locator("body")).not.toContainText("334.29")
    await expect(ops.locator("body")).not.toContainText("Confidential limit authority")
    await p.goto(url)
    await p.getByRole("link", { name: /USD.*超出额度/ }).click()
    await open(p, "申请单票例外", { reason: "Guarantee", evidence: "Confirmed by finance" })
    await expect(dialog(p)).toContainText("334.29")
    await save(p, "提交复核")
    await expect(p.locator(".heading .bill-tag")).toHaveText("待复核")
    await approve()
    await ops.reload()
    await expect(button(ops, "确认订舱")).toBeEnabled()
    await expect(ops.getByText(/交付.*请联系财务/)).toBeVisible()
    await peer.setViewportSize({ width: 375, height: 780 })
    await fit(peer)
    await open(peer, "撤销例外", { reason: "Withdrawn guarantee" })
    await save(peer, "撤销例外")
    await expect(peer.locator(".heading .bill-tag")).toHaveText("已撤销")
    await expect(peer.locator("main")).toContainText("Withdrawn guarantee")
    await ops.reload()
    await expect(button(ops, "确认订舱")).toBeDisabled()
  } finally {
    await peer.close()
    await ops.close()
  }
})
