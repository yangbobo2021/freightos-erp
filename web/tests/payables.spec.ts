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
