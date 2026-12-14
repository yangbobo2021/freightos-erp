// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  colleague,
  dialog,
  field,
  fit,
  link,
  open,
  peerAccess,
  save,
  unique,
} from "./support"
import { day } from "../src/labels"

test("plan whole shipments against shared capacity, pin a route, recompute and release", async ({
  page: p,
  add,
  browser,
}) => {
  const code = unique()
  const first = await add("customers", { name: "Birch " + code })
  const other = await add("customers", { name: "Ash " + code })
  const calendars = []
  for (const country of ["CN", "DE"])
    calendars.push(
      await add("work/calendars/0/new", {
        code: country + code,
        name: country + code,
        country,
        weekdays: "1234567",
        evidence: "Service",
        zone: country === "CN" ? "Asia/Shanghai" : "Europe/Berlin",
      }),
    )
  const lane = {
    origin: "CNSHA",
    destination: "DEBRE",
    mode: "ocean",
    direction: "export",
    equipment: "LCL",
  }
  const reviewer = await colleague(browser, add, "manager")
  let shared = ""
  try {
    const sign = await peerAccess(reviewer)
    for (const [i, carrier] of ["Swift", "Dedicated"].entries()) {
      const pool = await add("work/allotments/0/new", {
        carrier: carrier + " " + code,
        reference: "CT" + code + i,
        origin: lane.origin,
        equipment: lane.equipment,
        start: day(-1),
        end: day(34),
        total: 1,
        measure: "unit",
        segments: [
          { service: carrier, calendar: calendars[0].id, destination: lane.destination, transit: 7 },
        ],
        delivery: calendars[1].id,
        evidence: "Allocation",
      })
      const quota = await add(
        pool.link.slice(1) + "/allocate",
        { ceiling: 1, customer: i ? first.id : null, evidence: "Client quota" },
        1,
      )
      const url = quota.link.slice(1)
      if (!i) shared = String(quota.id)
      await add(
        url + "/tariff",
        {
          valid_from: day(),
          valid_until: day(29),
          basis: "unit",
          currency: "USD",
          buy: i ? 75 : 50,
          sell: 99,
          evidence: "Published rate",
        },
        1,
      )
      await sign(url + "/review", { decision: "approve", evidence: "Validated" }, 2)
    }
  } finally {
    await reviewer.close()
  }
  const job = (customer: number) =>
    add("shipments", {
      ...lane,
      customer,
      goods: "Paper",
      packages: 11,
      weight: 40,
      volume: 1,
      quantity: 1,
      ready_on: day(1),
    })
  const a = await job(first.id),
    b = await job(other.id)
  await p.goto("/shipments/" + a.id)
  await link(p, "智能分配").click()
  await expect(p.locator(".cp-entry")).toContainText(a.number)
  await field(p, "currency").selectOption("USD")
  await p.getByLabel("筛选单票").fill(b.number)
  await p.locator(".cp-candidates button").filter({ hasText: b.number }).click()
  await p.setViewportSize({ width: 375, height: 812 })
  await fit(p)
  await button(p, "生成分配方案").click()
  const row = p.locator('.cp-slice[data-job="' + a.id + '"]')
  const second = p.locator('.cp-slice[data-job="' + b.id + '"]')
  await expect(row.locator("header")).toContainText("Dedicated")
  await expect(row).toContainText("改选还差 1")
  await expect(row.locator(".cp-tradeoff")).toContainText("便宜 USD 25.00")
  await expect(row).toContainText(b.number)
  await expect(p.locator(".cp-kpis")).toContainText("125.00")
  await row.locator(".cp-current summary").click()
  await expect(row.locator(".cp-current .cp-basis")).toContainText("交付日历")
  await fit(p)
  await row.getByRole("combobox").selectOption(shared)
  await row.getByLabel("调整理由", { exact: false }).fill("Client instruction 435")
  await expect(button(p, "确认预留")).toHaveCount(0)
  await button(p, "重新计算").click()
  await expect(second.locator("header")).toContainText("运力冲突")
  await expect(second.locator(".cp-shift")).toContainText("未安排")
  await expect(p.locator(".cp-kpis")).toContainText("50.00")
  await fit(p)
  await button(p, "取消全部指定与暂缓").click()
  await button(p, "重新计算").click()
  await expect(second.locator("header")).toContainText("Swift")
  await p.setViewportSize({ width: 1360, height: 820 })
  await field(p, "evidence").fill("Confirmed contract " + code)
  await field(p, "checked").check()
  await button(p, "确认预留").click()
  await expect(p).toHaveURL(/work\/capacity-plans\/\d+$/)
  const record = p.url()
  await expect(p.locator(".cp-overview")).toContainText("125.00")
  await expect(p.locator(".cp-slice")).toHaveCount(2)
  await fit(p)
  await p.goto("/shipments/" + a.id)
  await p.getByRole("link", { name: /运力占用 · QD/ }).click()
  await expect(p).toHaveURL(record)
  await p.locator(".work-block").getByRole("link", { name: /^QD/ }).first().click()
  await open(p, "退还预留", { evidence: "Client postponed" })
  await save(p)
  await p.goto(record)
  await expect(p.locator(".work-block").filter({ hasText: "实际占用" })).toContainText("已退还")
  await expect(p.locator(".cp-kpis")).toContainText("125.00")
  await p.setViewportSize({ width: 360, height: 810 })
  await fit(p)
  const charge = await add("charges", {
    shipment: b.id,
    currency: "USD",
    direction: "AP",
    party: "Swift " + code,
    item: "Ocean freight",
    amount: 50,
  })
  await button(p, "刷新采购核对").click()
  const purchases = p.locator(".pc-desk")
  const item = purchases.locator('.pc-group[data-job="' + b.id + '"]')
  await expect(purchases).toContainText("已退还 1")
  await item.locator(":scope > summary").click()
  await expect(item).toContainText("项目与金额一致")
  await expect(item.locator(".pc-fee input")).toBeChecked()
  await fit(p)
  await field(item, "evidence").fill("Agreed " + code)
  await field(item, "checked").check()
  await button(item, "关联应付").click()
  await expect(item).toContainText("预估待开")
  await item.locator(".pc-fee").getByRole("link", { name: charge.number }).click()
  await expect(p).toHaveURL(/charges\/\d+$/)
  await p.getByRole("link", { name: /合同采购 ·/ }).click()
  await expect(p).toHaveURL(record)
  const bill = await add("bills", {
    issue_on: day(),
    due_on: day(20),
    reference: "SUP-" + code,
    evidence: "Vendor statement",
    lines: [{ charge: charge.id, version: charge.version, amount: 53, reason: "Supplier allowance" }],
    submit: true,
  })
  const reviewer2 = await colleague(browser, add, "manager")
  try {
    const approve = await peerAccess(reviewer2)
    await approve("bills/" + bill.id + "/approve", {}, bill.version)
  } finally {
    await reviewer2.close()
  }
  await p.reload()
  await expect(item).toContainText("已齐账")
  await expect(item.locator(".negative")).toContainText("3.00")
  await button(purchases, "关注 1").click()
  await expect(purchases.locator(".pc-group")).toHaveCount(1)
  await item.locator(":scope > summary").click()
  await expect(item.locator(".pc-fee")).toContainText(bill.number)
  await fit(p)
  await button(purchases, "询问本月偏差").click()
  const proof = dialog(p).locator(".answer-basis").last()
  await expect(proof).toContainText("Swift " + code)
  await link(proof, "打开报表").click()
  await expect(p).toHaveURL(/report=contractcost/)
  await expect(p.locator("main")).toContainText("Swift " + code)
  await fit(p)
})
