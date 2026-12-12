// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { button, colleague, dialog, field, fill, fit, lookup, open, save, test, unique } from "./support"

test("rank a jurisdiction schedule and confirm the classification independently", async ({
  page: p,
  browser,
  add,
}) => {
  const key = unique()
  const customer = await add("customers", { name: "Library " + key })
  const manager = await colleague(browser, add, "manager")
  const code = "490199" + String(parseInt(key, 16) % 10000).padStart(4, "0")
  const book = await add("work/tariff-books/0/new", {
    code: key,
    edition: "A",
    jurisdiction: "GB",
    flow: "import",
    valid_from: day(-1),
    valid_until: day(8),
    source: "Training",
    evidence: "Licensed",
    data:
      "code,description,hierarchy,unit,usable,note\n4901,Books,,,0,\n" +
      code +
      ",Printed reference books,Books,pcs,1,Test only\n",
  })
  try {
    await manager.goto(book.link)
    await open(manager, "复核税则", { evidence: "Authority checked" })
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText("在用")
    await p.goto("/work/classifications")
    await open(p, "智能归类", {
      sku: key,
      name: "Printed reference books",
      material: "paper",
      purpose: "library",
      valid_from: day(0),
    })
    await lookup(p, "owner", key)
    for (const [k, v] of Object.entries({ origin: "CN", jurisdiction: "GB", flow: "import" }))
      await field(dialog(p), k).selectOption(v)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText(code)
    await expect(dialog(p)).toContainText("排序分")
    await button(dialog(p), "核对方案").first().click()
    await expect(field(dialog(p), "sku")).toHaveValue(key)
    await fill(dialog(p), { rationale: "Composition and binding", evidence: "Binding sample" })
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待核定")
    const url = p.url()
    await manager.goto(url)
    await open(manager, "核定归类", { evidence: "Article reviewed independently" })
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText("已核定")
    const job = await add("shipments", {
      customer: customer.id,
      origin: "CNPVG",
      destination: "GBLHR",
      mode: "air",
      direction: "import",
      goods: "Books",
      quantity: 1,
      equipment: "LOOSE",
    })
    await add("cargo", {
      shipment: job.id,
      sku: key,
      country: "CN",
      goods: "Reference",
      package_type: "BOX",
      weight: "10",
      volume: "1",
      packages: 1,
    })
    await p.reload()
    await open(p, "关联货项", { evidence: "Approved" })
    await lookup(p, "cargo", job.number)
    await save(p)
    await expect(p.locator("main")).toContainText(job.number)
    await p.setViewportSize({ width: 375, height: 810 })
    await fit(p)
  } finally {
    await manager.close()
  }
})
