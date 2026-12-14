// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, field, dialog, open, save, fill, link, unique, colleague, fit } from "./support"
import { day } from "../src/labels"

test("read CSV charges, explain an AP variance and review the bill with its source", async ({
  page: p,
  add,
  browser,
}) => {
  const value = unique(),
    name = "Ice " + value
  const client = await add("customers", { name: "Importer " + value })
  const jobs: { number: string }[] = []
  for (const [i, cost] of ["191", "172"].entries()) {
    const job = await add("shipments", {
      origin: "NLRTM",
      destination: "CNSHA",
      direction: "import",
      equipment: "20GP",
      quantity: 1,
      hbl: "H" + i + value,
      customer: client.id,
    })
    await add("charges", {
      direction: "AP",
      shipment: job.id,
      item: "Ocean freight",
      currency: "EUR",
      amount: cost,
      party: name,
    })
    jobs.push(job)
  }
  const body = [
    "供应商,发票号,开票日期,到期日,币种,总计,单票号,费用项,金额,税额",
    ...[191, 184].map((v, i) =>
      [name, "IV" + value, day(), day(30), "EUR", "375", jobs[i].number, "海运费", v, 0].join(","),
    ),
  ].join("\n")
  await p.goto("/charges")
  await link(p, "供应商对账").click()
  await open(p, "收录账单")
  await field(dialog(p), "file").setInputFiles({
    name: "test.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(body),
  })
  await save(p, "收录并读取")
  await expect(field(p, "vendor")).toHaveValue(name)
  const url = p.url()
  await expect(field(p, "amount-1")).toHaveValue("184")
  await field(p, "ref-1").focus()
  await field(p, "amount-0").hover()
  await expect(field(p, "ref-1")).toBeFocused()
  await expect(p.locator(".ap-text .marked")).toContainText(jobs[1].number)
  await button(p, "匹配应付预估").click()
  await expect(p.locator(".ap-winner")).toHaveCount(2)
  await expect(p.locator(".ap-compare").last()).toContainText("12.00")
  await expect(p.locator(".ap-pair").first()).toContainText("建议匹配")
  await p.setViewportSize({ width: 375, height: 780 })
  await fit(p)
  await fill(p, { "reason-1": "Surcharge confirmed", evidence: "Agreed supplement A104" })
  await button(p, "生成应付账单并送审").click()
  await expect(p.locator(".bill-tag")).toHaveText("待复核")
  await expect(button(p, "复核并入账")).toHaveCount(0)
  const reviewer = await colleague(browser, add, "finance")
  try {
    await reviewer.goto(p.url())
    await link(reviewer, "核对供应商原件").click()
    await expect(reviewer).toHaveURL(url)
    await expect(reviewer.locator(".ap-review").last()).toContainText("Surcharge confirmed")
    await reviewer.locator(".ap-grid .card-header h2 a").first().click()
    await open(reviewer, "复核并入账")
    await save(reviewer, "复核并入账")
    await expect(reviewer.locator(".bill-tag")).toHaveText("已开立")
    await expect(reviewer.locator(".bill-facts")).toContainText("EUR 375.00")
    await p.goto(url)
    await expect(p.locator(".ap-explain").last()).toContainText("2/2")
    await expect(button(p, "生成应付账单并送审")).toHaveCount(0)
    await fit(p)
  } finally {
    await reviewer.close()
  }
})

test("One airline charge follows three imports through weight allocation and independent review", async ({
  page: p,
  add,
  browser,
}) => {
  const key = unique()
  const lane = { origin: "DEFRA", destination: "CNPVG", direction: "import", mode: "air" }
  const vendor = "Blue Air " + key
  const master = await add("consols", {
    ...lane,
    carrier: vendor,
    vessel: "A350",
    voyage: "LW827",
    mbl: "938-12345675",
    etd: day(-3),
    eta: day(-2),
  })
  const jobs: string[] = []
  for (const [i, name] of ["Camera", "Glass", "Gears"].entries()) {
    const party = name + " " + key
    const buyer = await add("customers", { name: party })
    const j = await add("shipments", {
      ...lane,
      customer: buyer.id,
      consol: master.id,
      goods: "Components",
      packages: [3, 4, 2][i],
      volume: ["0.7", "1.51", "0.814"][i],
      weight: ["83.5", "320", "128"][i],
      quantity: 1,
      equipment: "LOOSE",
      hbl: "BK" + key + i,
    })
    jobs.push(j.number)
    await add("charges", {
      shipment: j.id,
      party: vendor,
      item: "Air freight",
      direction: "AP",
      currency: "USD",
      amount: ["390", "810", "438"][i],
    })
    await add("charges", {
      shipment: j.id,
      party,
      item: "Air freight",
      direction: "AR",
      currency: "USD",
      amount: ["540", "975", "566"][i],
    })
  }
  const packet = await add("payables", {
    text: [
      "供应商：" + vendor,
      "Invoice No: BA-8827-" + key,
      "开票日期：" + day(-1),
      "Due date: " + day(15),
      "Currency: USD",
      "938-12345675 | 空运费 | 1729.25 | 102.55",
      "Grand total: USD 1729.25",
    ].join("\n"),
  })
  // A local document can arrive before the office-wide currency directory.
  let resume!: () => void
  const held = new Promise<void>((resolve) => {
    resume = resolve
  })
  const slow = "**/api/geography/"
  let delayed = false
  await p.route(slow, async (route) => {
    delayed = true
    await held
    await route.continue()
  })
  await p.goto("/payables/" + packet.id)
  try {
    await expect(field(p, "currency")).toHaveValue("USD")
    await expect.poll(() => delayed).toBe(true)
    await button(p, "匹配应付预估").click()
    await expect(p.locator(".ap-chip")).toHaveText("主单涉及多票")
  } finally {
    resume()
  }
  await expect(p.locator(".ap-winner")).toHaveCount(0)
  await expect(button(p, "生成应付账单并送审")).toBeDisabled()
  await button(p, "分摊至多票").click()
  await expect(field(dialog(p), "consol")).toHaveValue(master.number)
  await button(p, "核对分单与预估").click()
  await expect(dialog(p).locator(".sc-job.active")).toHaveCount(3)
  await field(dialog(p), "basis").selectOption("chargeable")
  await fill(dialog(p), { divisor: "6000", increment: "0.5" })
  await button(p, "核算分摊 · 3").click()
  await expect(dialog(p).locator(".sc-part").nth(0)).toContainText("117.000")
  await expect(dialog(p).locator(".sc-part").nth(1)).toContainText("965.73")
  await expect(dialog(p).locator(".sc-part").nth(2)).toContainText("386.09")
  await expect(dialog(p).locator(".sc-totals")).toContainText("1,626.70")
  await p.setViewportSize({ width: 375, height: 810 })
  await fit(p)
  await expect
    .poll(() => dialog(p).evaluate((el) => el.scrollWidth - el.clientWidth))
    .toBeLessThanOrEqual(1)
  await field(dialog(p), "allocationReason").fill("BA-36A · 0.5 kg")
  await field(dialog(p), "allocationChecked").check()
  await button(p, "采用分摊").click()
  await expect(p.locator(".sc-part")).toHaveCount(3)
  await expect(p.locator(".ap-match-summary").last()).toContainText("91.25")
  await fit(p)
  await field(p, "evidence").fill("Original + house list")
  await button(p, "生成应付账单并送审").click()
  await expect(p.locator(".bill-tag")).toHaveText("待复核")
  const box = p.locator(".ip-card")
  await expect(box.locator(".ip-main")).toContainText("443.00")
  await expect(box.locator(".ip-main")).toContainText("454.30")
  await expect(box.locator(".ip-main")).toContainText("+11.30")
  await expect(box.locator(".ip-metrics")).toContainText("91.25")
  await expect(box.locator(".ip-metrics")).toContainText("-11.30")
  await box.locator(".ip-list > summary").click()
  const first = box.locator(".ip-job").first()
  await expect(first.locator("summary")).toContainText(jobs[1])
  await first.locator("summary").click()
  for (const v of ["-98.46", "66.54", "165.00", "908.46", "57.27", "原件行 1"])
    await expect(first).toContainText(v)
  await fit(p)
  await button(p, "解释变化").click()
  await expect(dialog(p).locator(".answer .prose")).toContainText(jobs[1] + " 降幅最大")
  await expect(dialog(p).locator(".answer-basis")).toContainText("关联报表仍按预估")
  await button(dialog(p), "关闭").click()
  const url = p.url()
  await first.locator("a").filter({ hasText: "当前报表仍按预估" }).click()
  await expect(p.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("165.00")
  const reviewer = await colleague(browser, add, "accountant")
  try {
    await reviewer.goto(url)
    await link(reviewer, "核对供应商原件").click()
    await expect(reviewer.locator(".sc-record")).toHaveCount(1)
    await expect(reviewer.locator(".sc-part").nth(2)).toContainText(jobs[2])
    await expect(reviewer.locator(".sc-reason")).toContainText("BA-36A")
    await reviewer.locator(".ap-grid .card-header h2 a").first().click()
    await open(reviewer, "复核并入账")
    await expect(dialog(reviewer).locator(".ip-vote")).toContainText(jobs[1])
    await expect(dialog(reviewer).locator(".ip-vote")).toContainText("+11.30")
    await save(reviewer, "复核并入账")
    await expect(reviewer.locator(".bill-tag")).toHaveText("已开立")
    await expect(reviewer.locator(".bill-facts")).toContainText("USD 1,729.25")
    await button(reviewer, "EN").click()
    await expect(reviewer.locator(".ip-scope")).toContainText("Posted")
    await reviewer.locator(".ip-list > summary").click()
    await expect(reviewer.locator(".ip-inside > .ip-then")).toContainText("Reviewed at posting")
    await reviewer.locator(".ip-job > summary").first().click()
    await reviewer.locator(".ip-job a").filter({ hasText: "Live analysis" }).first().click()
    await expect(reviewer.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("66.54")
    await reviewer.goto(url)
    await link(reviewer, "Review source").click()
    await expect(reviewer.locator(".sc-record")).toContainText("Air chargeable kg")
    await expect(reviewer.locator(".sc-record .sc-part")).toHaveCount(3)
    await fit(reviewer)
  } finally {
    await reviewer.close()
  }
})
