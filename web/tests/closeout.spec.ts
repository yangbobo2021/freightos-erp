// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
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

test("Recheck a delivered shipment after a finance colleague posts a last charge", async ({
  page: p,
  add,
  browser,
}) => {
  const id = unique()
  const name = "Northwind " + id
  const customer = await add("customers", { name })
  const lane = { origin: "CNPVG", destination: "DEFRA", mode: "air", direction: "export" }
  const c = await add("consols", {
    ...lane,
    carrier: "Pine",
    mbl: "AW-" + id,
    voyage: "PN5",
    vessel: "B777",
    etd: day(-3),
    eta: day(-2),
  })
  const j = await add("shipments", {
    ...lane,
    customer: customer.id,
    consol: c.id,
    booking: "BT-" + id,
    goods: "Lamps",
    weight: "15",
    volume: "0.07",
    packages: 2,
    equipment: "LOOSE",
    quantity: 1,
    direct: true,
  })
  const file = "/shipments/" + j.id
  let version = j.version
  for (const stage of ["booked", "loaded", "cleared", "departed", "arrived", "delivered"]) {
    const action = await add(
      "shipments/" + j.id + "/advance",
      { stage, evidence: "Verified " + stage, occurred_on: day(-1) },
      version,
    )
    version = action.version
  }
  const finance = await colleague(browser, add, "finance")
  try {
    const post = await peerAccess(finance)
    await p.goto(file)
    const checks = p.getByRole("region", { name: "结案核对" })
    await expect(checks).toContainText("可提交结案")
    await open(p, "结案", { evidence: "All deliveries reconciled" })
    const charge = await post("charges", {
      shipment: j.id,
      amount: "1880",
      currency: "JPY",
      direction: "AR",
      item: "Last handling",
      party: name,
    })
    await button(dialog(p), "确认").click()
    await expect(dialog(p).getByRole("alert")).toContainText(/未核销|已更新/)
    await button(dialog(p), "取消").click()
    await button(checks, "重新核对").click()
    await expect(checks).toContainText("结案待处理 · 1")
    await p.setViewportSize({ width: 375, height: 812 })
    await fit(p)
    await expect(checks.getByRole("link", { name: /费用核销.*未核销费用/ })).toHaveAttribute(
      "href",
      file + "?tab=charges",
    )
    await expect(checks.getByRole("link", { name: /应付.*仅提醒/ })).toHaveAttribute(
      "href",
      file + "?tab=charges",
    )
    await button(p, "分析此票").click()
    await button(dialog(p), "这票能结案吗？").click()
    const proof = dialog(p).locator(".answer-basis")
    await expect(proof).toContainText("仍有未核销费用")
    await button(dialog(p), "核对本票收付").click()
    await expect(proof).toHaveCount(2)
    await expect(dialog(p)).toContainText("JPY")
    await expect(proof.last()).toContainText("Last handling")
    await proof.first().getByRole("link").filter({ hasText: "费用核销" }).click()
    await expect(p).toHaveURL(file + "?tab=charges")
    await expect(p.locator("body")).toContainText("Last handling")
    await p.reload()
    const tabs = p.getByRole("navigation", { name: "单票栏目" })
    const current = tabs.locator("[aria-current]")
    await expect(current).toHaveText("费用")
    await expect(current).toBeInViewport({ ratio: 0.99 })
    await expect(p.locator(".job-progress [aria-current=step]")).toBeInViewport({ ratio: 0.97 })
    await current.press("Home")
    await expect(tabs.getByRole("button").first()).toBeFocused()
    await expect(p).toHaveURL(file + "?tab=charges")
    await p.keyboard.press("End")
    await p.keyboard.press("Enter")
    await expect(p).toHaveURL(file + "?tab=tasks")
    await expect(current).toBeInViewport({ ratio: 0.99 })
    await p.getByLabel("选择单票栏目").selectOption("charges")
    await expect(p).toHaveURL(file + "?tab=charges")
    await expect(p.locator("body")).toContainText("Last handling")
    const after = await currentRecord(p, file)
    expect(after.stage).toBe("delivered")
    expect(after.milestones).toHaveLength(6)
    await p.goto(file)
    await expect(checks).toContainText("仍有未核销费用")
    const target = "charges/" + charge.id
    const invoice = await post(
      target + "/invoice",
      { invoice: "DB-" + id, due_on: day() },
      charge.version,
    )
    await post(
      target + "/pay",
      { amount: "1880", reference: "BANK-" + id, paid_on: day() },
      invoice.version,
    )
    await button(checks, "重新核对").click()
    await expect(checks).toContainText("可提交结案")
    await open(p, "结案", { evidence: "Cleared " + id })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已结案")
    await expect(checks).toHaveCount(0)
    const closed = await currentRecord(p, file)
    expect(closed.milestones).toHaveLength(7)
    expect(closed.stage).toBe("closed")
    await expect(link(p, "费用结算")).toHaveCount(0)
    await button(p, "打开菜单").click()
    await expect(link(p, "费用结算")).toHaveAttribute("href", "/charges")
    await button(p, "关闭菜单").click()
    await p.setViewportSize({ width: 1440, height: 860 })
    await expect(link(p, "费用结算")).toHaveCount(1)
    await expect(p.getByLabel("选择单票栏目")).toHaveCount(0)
    await p.locator(".lang").click()
    await p.setViewportSize({ width: 320, height: 812 })
    await expect(p.getByLabel("Choose section")).toBeVisible()
    await expect(p.locator(".job-progress [aria-current=step]")).toBeInViewport({ ratio: 0.97 })
    await fit(p)
  } finally {
    await finance.close()
  }
})
