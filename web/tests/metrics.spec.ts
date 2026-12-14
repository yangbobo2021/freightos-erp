// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, field, unique, link, button, fit, open, save, dialog, fill, colleague } from "./support"
import { day } from "../src/labels"

test("filter trade flow and trace a data point to its two contributing freight records", async ({
  page: p,
  add,
  browser,
}) => {
  const party = "Analysis House " + unique()
  const client = await add("customers", { name: party })
  const common = { customer: client.id, origin: "CNSHA", destination: "NLRTM" }
  const sea = await add("shipments", {
    ...common,
    equipment: "40HQ",
    quantity: 2,
    packages: 10,
    weight: "1111.291",
    volume: "8.105",
    reference: "SEA-" + unique(),
  })
  const air = await add("shipments", {
    ...common,
    mode: "air",
    equipment: "LOOSE",
    origin: "CNPVG",
    destination: "DEFRA",
    direction: "import",
    quantity: 24,
    packages: 24,
    weight: "330.013",
    reference: "AIR-" + unique(),
  })
  await add("charges", {
    party,
    shipment: air.id,
    item: "Private price",
    direction: "AR",
    currency: "USD",
    amount: "7777.77",
  })
  await p.goto("/analytics")
  await open(p, "筛选")
  await fill(dialog(p), { q: party })
  await save(p, "应用筛选")
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(2)
  await expect(p.locator(".mt-kpis")).toContainText("1,441.304")
  await p.getByLabel("分组维度").selectOption("stage")
  await expect(p.locator(".mt-rank").filter({ hasText: "待订舱或预报" })).toHaveCount(1)
  const jobs = p.locator(".mt-records tbody tr")
  await expect(jobs.filter({ hasText: air.number })).toContainText("待预报")
  await expect(jobs.filter({ hasText: sea.number })).toContainText("待订舱")
  await button(jobs.filter({ hasText: air.number }), "核对").click()
  await expect(dialog(p)).toContainText("待预报")
  await expect(dialog(p)).not.toContainText("待订舱")
  await button(dialog(p), "关闭").click()
  await p.getByLabel("分析指标").selectOption("planned")
  await expect(p.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("2")
  await p.getByLabel("分组维度").selectOption("customer")
  const group = p.locator(".mt-rank").filter({ hasText: party })
  await group.click()
  await p.locator(".mt-plot button").last().click()
  await expect(p.locator(".mt-subset")).toContainText(day())
  await p.getByLabel("指标贡献").selectOption("positive")
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
  await expect(link(p, sea.number)).toBeVisible()
  await button(p, "核对").click()
  await expect(dialog(p)).toContainText("4.00 TEU")
  await expect(dialog(p)).toContainText(party)
  await button(dialog(p), "关闭").click()
  await button(p, "清除下钻").click()
  await expect(link(p, air.number)).toBeVisible()
  await button(p, "报价转化").click()
  await expect(p.locator(".mt-kpis")).toContainText("报价转化率")
  await button(p, "空运订舱").click()
  await expect(p.locator(".mt-kpis")).toContainText("承运确认率")
  await button(p, "海运订舱").click()
  await expect(p.locator(".mt-kpis")).toContainText("首次接受率")
  await button(p, "货量与流向").click()
  await p.setViewportSize({ width: 375, height: 780 })
  await expect(p.locator(".mt-graph")).toBeVisible()
  await fit(p)
  const peer = await colleague(browser, add, "ops")
  try {
    await peer.goto("/performance?f_mode=air&q=" + encodeURIComponent(party))
    await expect(peer.locator(".mt-graph")).toBeVisible()
    await expect(button(peer, "报价转化")).toHaveCount(0)
    await expect(link(peer, "区间简报")).toHaveCount(0)
    await expect(peer.locator("body")).not.toContainText("7,777.77")
    await link(peer, air.number).click()
    await expect(peer).toHaveURL(new RegExp("/shipments/" + air.id))
    await expect(peer.locator("body")).not.toContainText("Private price")
  } finally {
    await peer.close()
  }
})

test("switch the operational date basis and retain an empty report without inventing on-time records", async ({
  page: p,
  add,
}) => {
  const client = await add("customers", { name: "Missing schedule " + unique() })
  await add("shipments", {
    customer: client.id,
    origin: "CNSHA",
    destination: "NLRTM",
    equipment: "LCL",
    quantity: 7,
  })
  await p.goto("/analytics?report=service&by=created&f_customer=" + client.id)
  await expect(p.locator(".mt-kpis button").first().locator("b")).toHaveText("—")
  await p.getByLabel("指标贡献").selectOption("absent")
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
  await p.getByLabel("统计日期口径").selectOption("arrive")
  await expect(p.locator(".mt-none")).toBeVisible()
  await p.locator(".mt-fields button").first().click()
  await field(dialog(p), "from_on").fill(day(-70))
  await save(p, "应用期间")
  await expect(button(p, "周")).toHaveAttribute("aria-pressed", "true")
  await p.setViewportSize({ width: 390, height: 810 })
  await fit(p)
})
