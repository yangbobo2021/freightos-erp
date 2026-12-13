// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, button, colleague, dialog, fit, link, unique } from "./support"

test("Reconcile one shipment in each currency and carry the same job and dates to analytics", async ({
  page: p,
  add,
  browser,
}) => {
  const party = "Quayside instruments " + unique()
  const client = await add("customers", { name: party })
  const lane = { mode: "air", direction: "import", origin: "DEFRA", destination: "CNPVG" }
  const master = await add("consols", {
    ...lane,
    carrier: "Meridian",
    vessel: "WN4",
    voyage: "NW01",
    etd: day(-4),
    eta: day(-2),
  })
  const job = await add("shipments", {
    ...lane,
    customer: client.id,
    consol: master.id,
    booking: "E-" + unique(),
    equipment: "LOOSE",
    quantity: 1,
  })
  const base = { party, shipment: job.id }
  const ar = await add("charges", {
    ...base,
    direction: "AR",
    currency: "USD",
    item: "Line haul",
    amount: "742.85",
  })
  const ap = await add("charges", {
    ...base,
    direction: "AP",
    currency: "USD",
    item: "Ground handling",
    amount: "316.25",
  })
  const yen = await add("charges", {
    ...base,
    direction: "AP",
    currency: "JPY",
    item: "Terminal fee",
    amount: "91738",
  })
  const issued = await add(
    "charges/" + ar.id + "/invoice",
    { invoice: "DE-" + unique(), issue_on: day(-5), due_on: day(-1) },
    ar.version,
  )
  await add(
    "charges/" + ar.id + "/pay",
    { reference: "PAY-" + unique(), amount: "140", paid_on: day() },
    issued.version,
  )
  const path = "/shipments/" + job.id
  await p.goto(path)
  await button(p, "业务结果").click()
  const data = p.getByRole("region", { name: /^(单票表现|Job results)$/ })
  await expect(data.locator(".job-result-timing")).toContainText(day(-4))
  await expect(data.locator(".job-result-timing")).toContainText("回执待核")
  const code = data.getByLabel("结果币种")
  await code.selectOption("USD")
  const kpi = data.locator(".job-result-numbers dd")
  await expect(kpi).toHaveText(["426.60", "57.43%", "602.85", "0.00"])
  await expect(data.locator(".job-result-open")).toContainText("USD 602.85")
  await expect(data.locator(".job-result-open")).toContainText("逾期")
  await button(data, "核对本票毛利").click()
  await expect(dialog(p).locator(".answer .prose")).toContainText("预计业务毛利 426.60")
  const evidence = dialog(p).getByLabel("回答依据")
  await expect(evidence).toContainText("USD · 已开账毛利")
  await link(evidence, "打开原记录").click()
  await expect(dialog(p)).toHaveCount(0)
  await code.selectOption("USD")
  await link(data, "核对本票毛利报表").click()
  await expect(p).toHaveURL(/\/analytics\?report=profit/)
  expect(new URL(p.url()).searchParams.get("f_job")).toBe(String(job.id))
  await expect(p.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("426.60")
  await p.goBack()
  await expect(code).toHaveValue("USD")
  await link(data, "查看本币种费用").click()
  await expect(link(p, ar.number)).toBeVisible()
  await expect(link(p, ap.number)).toBeVisible()
  await expect(link(p, yen.number)).toHaveCount(0)
  await link(p, "查看所有币种").click()
  await expect(link(p, yen.number)).toBeVisible()
  await link(p, "核对业务毛利").click()
  await code.selectOption("JPY")
  await expect(kpi).toHaveText(["-91,738", "—", "0", "0"])
  await expect(data.locator(".job-result-open")).toHaveCount(0)
  await p.locator(".lang").click()
  await p.setViewportSize({ width: 360, height: 800 })
  await expect(data.locator(".job-result-numbers")).toContainText("Projected profit")
  await fit(p)
  await link(data, "Lane performance").click()
  await expect(p).toHaveURL(/report=service/)
  const q = new URL(p.url()).searchParams
  expect(q.get("f_lane")).toEqual("DEFRA-CNPVG")
  expect(q.get("f_direction")).toBe("import")
  expect(q.get("f_mode")).toBe("air")
  expect(q.get("by")).toBe("created")
  const peer = await colleague(browser, add, "ops")
  try {
    await peer.setViewportSize({ width: 360, height: 820 })
    await peer.goto(path + "?tab=charges")
    const jump = peer.getByLabel("选择单票栏目")
    await expect(jump).toHaveValue("overview")
    await expect(jump.locator("option[value=charges]")).toHaveCount(0)
    await button(peer, "履约结果").click()
    const summary = peer.locator(".job-results")
    await expect(summary).toContainText("运输时效")
    await expect(summary).not.toContainText("收支")
    await expect(summary).not.toContainText("742.85")
    await expect(summary.locator("select")).toHaveCount(0)
    await button(summary, "核对本票时效").click()
    await expect(dialog(peer).locator(".answer .prose")).toContainText("未有实际回执")
    await expect(dialog(peer)).not.toContainText("毛利")
  } finally {
    await peer.close()
  }
})
test("Long freight amounts remain legible on a phone and the assistant stays above the results", async ({
  page: p,
  add,
}) => {
  const party = "Billing " + unique()
  const client = await add("customers", { name: party })
  const job = await add("shipments", {
    customer: client.id,
    origin: "CNPVG",
    destination: "DEFRA",
    equipment: "LOOSE",
    quantity: 1,
    mode: "air",
  })
  await add("charges", {
    shipment: job.id,
    item: "Handling",
    direction: "AR",
    currency: "KWD",
    amount: "12345678.501",
    party,
  })
  await p.goto("/shipments/" + job.id + "?tab=results")
  await expect(p.locator(".job-result-numbers")).toContainText("12,345,678.501")
  await p.locator(".lang").click()
  for (const width of [1210, 1004, 820, 490, 360, 320]) {
    await p.setViewportSize({ width, height: 790 })
    await expect(button(p.locator(".topbar"), "Assistant")).toBeVisible()
    await expect(p.locator(".job-result-settled")).toContainText("Gross balances")
    await fit(p)
    expect(
      await p
        .locator(".job-results td")
        .evaluateAll((nodes) => nodes.every((node) => node.scrollWidth <= node.clientWidth + 1)),
    ).toBe(true)
  }
  await button(p.locator(".topbar"), "Assistant").click()
  await expect(dialog(p).getByLabel("Business question")).toBeVisible()
})
