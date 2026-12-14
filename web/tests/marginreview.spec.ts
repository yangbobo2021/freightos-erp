// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  open,
  save,
  fit,
  dialog,
  unique,
  colleague,
  peerAccess,
  currentRecord,
  link,
} from "./support"
import { day } from "../src/labels"

test("Trace a change from the quote to its bill and recheck the approved job against current profit", async ({
  page: p,
  add,
  browser,
}) => {
  const party = "Harbor East " + unique()
  const customer = await add("customers", { name: party })
  const offer = await add("quotes", {
    customer: customer.id,
    quantity: 1,
    equipment: "20GP",
    currency: "USD",
    buy: "470",
    sell: "570",
    valid_until: day(5),
    carrier: "North",
    origin: "CNSHA",
    destination: "NLRTM",
  })
  const path = "quotes/" + offer.id
  const accepted = await add(path + "/review", { decision: "approved" }, offer.version)
  const job = await add(path + "/accept", { evidence: "Written confirmation" }, accepted.version)
  const base = { shipment: job.id, currency: "USD", direction: "AP", party }
  const handling = await add("charges", { ...base, item: "Port handling", amount: "45" })
  const clerk = await colleague(browser, add, "finance")
  const draft = await add("bills", {
    issue_on: day(),
    due_on: day(7),
    reference: "PAY-" + unique(),
    evidence: "Vendor invoice",
    lines: [
      { charge: handling.id, version: handling.version, amount: "55", tax: "5", reason: "Storage" },
    ],
    submit: true,
  })
  const review = await peerAccess(clerk)
  const bill = await review("bills/" + draft.id + "/approve", {}, draft.version)
  await clerk.close()
  const url = "/shipments/" + job.id + "?tab=results&currency=USD"
  await p.goto(url)
  const margin = p.getByRole("region", { name: "毛利差异来源" })
  await expect(margin.locator("h3")).toContainText("-50.00")
  await expect(margin.locator(":scope > .mr-effects dd")).toHaveText([
    "-45.00",
    "-10.00",
    "0.00",
    "+5.00",
  ])
  const line = margin.locator(".mr-line").filter({ hasText: "Port handling" })
  await line.locator("summary").click()
  await expect(line).toContainText("现额 55.00")
  await expect(link(line, handling.number)).toHaveAttribute("href", "/charges/" + handling.id)
  const source = line.locator('a[href^="/bills/"]')
  await expect(source).toContainText(bill.number)
  await fit(p)
  await source.click()
  await expect(p).toHaveURL("/bills/" + bill.id)
  await expect(p.locator(".heading h1")).toContainText(bill.number)
  await p.goBack()
  await button(margin, "研判毛利差异").click()
  await expect(p).toHaveURL(/\/studio\/\d+$/)
  await expect(margin).toContainText("研判时的凭据")
  await expect(p.locator(".evidence-fields")).toContainText("待订舱")
  await expect(margin.locator("h3")).toContainText("-50.00")
  await add("charges", { ...base, item: "Customs service", amount: "70" })
  await button(p, "重新核验").click()
  await expect(button(p, "按最新依据重算")).toBeVisible()
  await open(p, "按最新依据重算", { reason: "确认代理补录费用已生效" })
  await save(p, "按最新依据重算")
  await expect(margin.locator("h3")).toContainText("-120.00")
  await expect(margin.locator("footer")).toContainText("-20.00")
  await open(p, "建立跟进任务")
  await expect(dialog(p)).toContainText("原费用、账单及客户沟通均保持不变")
  await save(p)
  const proof = p.locator(".effect-body>.effect-proof")
  await expect(proof.locator(".effect-profit")).toContainText("-20.00 / -20.00")
  const entry = await currentRecord(p, new URL(p.url()).pathname.replace("/studio/", "/briefs/"))
  const task = await currentRecord(p, "/tasks/" + entry.task)
  await add("tasks/" + entry.task + "/complete", { resolution: "Checked invoice" }, task.version)
  await button(p, "更新成效依据").click()
  await expect(proof).toContainText("原问题仍触发跟进条件")
  await expect(p.locator(".btn.primary").filter({ hasText: task.number })).toContainText("已完成")
  await expect(button(p, "撤回行动")).toHaveCount(0)
  await add("charges", { ...base, item: "Additional recovery", amount: "120", direction: "AR" })
  await button(p, "更新成效依据").click()
  await expect(proof.locator(".effect-profit")).toContainText("-20.00 / 100.00")
  await expect(proof).toContainText("原问题目前未触发跟进条件")
  await expect(margin.locator("h3")).toContainText("-120.00")
  await fit(p)
  await proof.locator(".effect-profit a").click()
  await expect(p).toHaveURL(url)
  await expect(margin.locator("h3")).toContainText("0.00")
  await expect(button(margin, "研判毛利差异")).toHaveCount(0)
})

test("Review a three-decimal loss with no quote on a phone and keep the operations view unpriced", async ({
  page: p,
  add,
  browser,
}) => {
  const party = "Horizon Materials " + unique()
  const customer = await add("customers", { name: party })
  const job = await add("shipments", {
    customer: customer.id,
    origin: "CNPVG",
    destination: "ATVIE",
    mode: "air",
    direction: "import",
    quantity: 1,
    equipment: "LOOSE",
  })
  const base = { party, shipment: job.id, direction: "AP" }
  await add("charges", { ...base, currency: "JPY", item: "Unrelated charge", amount: "91738" })
  const item = "Terminal handling and import agency"
  const line = await add("charges", { ...base, currency: "KWD", item, amount: "12.056" })
  const url = "/shipments/" + job.id + "?tab=results&currency=KWD"
  await p.setViewportSize({ width: 360, height: 800 })
  await p.goto(url)
  await expect(p.locator(".heading h1")).toContainText("待预报")
  await button(p, "个人菜单").click()
  await button(p, "English").click()
  const margin = p.getByRole("region", { name: "Profit breakdown" })
  await expect(margin).toContainText("No accepted quote")
  await expect(margin).not.toContainText("91,738")
  await expect(margin.locator("h3")).toContainText("-12.056")
  await margin.locator("summary").click()
  await expect(link(margin, line.number)).toHaveAttribute("href", "/charges/" + line.id)
  await fit(p)
  await button(margin, "Review margin").click()
  await expect(margin).toContainText("Figures saved at review")
  await expect(p.locator(".evidence-fields")).toContainText("Awaiting pre-alert")
  await expect(button(p, "Create follow-up")).toBeVisible()
  await fit(p)
  await link(p, "Check current profit").click()
  await expect(p).toHaveURL(url)
  await expect(margin.locator("h3")).toContainText("-12.056")
  const peer = await colleague(browser, add, "ops")
  try {
    await peer.goto(url)
    await expect(peer.locator(".job-result-timing")).toBeVisible()
    await expect(peer.locator(".mr-bridge")).toHaveCount(0)
    await expect(peer.locator("body")).not.toContainText("12.056")
  } finally {
    await peer.close()
  }
})
