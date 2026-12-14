// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  link,
  field,
  dialog,
  open,
  save,
  fit,
  unique,
  colleague,
  currentRecord,
  printedPage,
  type Add,
} from "./support"
import { day } from "../src/labels"

async function setUp(add: Add, key: string) {
  const party = "Flora " + key
  const company = await add("customers", {
    name: party,
    terms_days: 15,
    address: "Office 7, Station Road",
  })
  const base = {
    mode: "air",
    direction: "import",
    origin: "CNPVG",
    destination: "USLAX",
    equipment: "LOOSE",
    quantity: 1,
    category: "general",
    packages: 4,
    weight: "125",
    volume: "0.75",
    customer: company.id,
  }
  const job = await add("shipments", { ...base, hbl: "AW1-" + key })
  const other = await add("shipments", { ...base, hbl: "AW2-" + key })
  const core = {
    direction: "AR",
    party,
    shipment: job.id,
    item: "Air freight",
    currency: "USD",
    amount: "1500.00",
  }
  const main = await add("charges", core)
  const jpy = await add("charges", { ...core, currency: "JPY", amount: "3100", item: "Transfer" })
  await add("charges", { ...core, shipment: other.id, amount: "233.22", item: "Screening" })
  await add("charges", { ...core, party: "Outside " + key, amount: "70", item: "Other account" })
  await add("charges", { ...core, direction: "AP", amount: "955", item: "Supplier buy" })
  return { party, main, jpy }
}

test("Prepare grouped air receivables and follow an independent posting back to its original run", async ({
  page: p,
  add,
  browser,
}) => {
  const key = unique()
  const { main, party, jpy } = await setUp(add, key)
  const peer = await colleague(browser, add, "accountant")
  try {
    await p.goto("/bills")
    await link(p, "批量制单").click()
    await field(p, "party").fill(key)
    await field(p, "mode").selectOption("air")
    await field(p, "direction").selectOption("import")
    await button(p, "查找费用").click()
    await expect(p.locator(".run-group")).toHaveCount(2)
    await expect(p.locator(".run-line")).toHaveCount(3)
    await expect(p.locator(".run-line .run-job").filter({ hasText: "进口 · 待预报" })).toHaveCount(3)
    await expect(p.locator(".run-picked")).not.toContainText("待订舱")
    await expect(p.locator(".run-picked")).not.toContainText("Supplier buy")
    await p.locator(".run-excluded summary").click()
    await expect(p.locator(".run-excluded")).toContainText("没有同名往来档案")
    await p.getByLabel("全选本页可用费用").check()
    await p.getByLabel("内含税额 " + jpy.number).fill("1.50")
    await expect(button(p, "预览并送审")).toBeDisabled()
    await p.getByLabel("内含税额 " + jpy.number).fill("100")
    await p.getByLabel("内含税额 " + main.number).fill("33.22")
    await expect(p.locator(".run-selection")).toContainText("USD 1,733.22")
    await expect(p.locator(".run-selection")).toContainText("JPY 3,100")
    await fit(p)
    await p.setViewportSize({ width: 375, height: 830 })
    await fit(p)
    await button(p, "预览并送审").click()
    await expect(dialog(p)).toContainText("USD 1,700.00")
    await expect(dialog(p)).toContainText("JPY 3,000")
    await expect(dialog(p)).toContainText(day(15))
    await dialog(p).locator("summary").filter({ hasText: "USD" }).click()
    await expect(
      dialog(p)
        .locator("details[open]")
        .getByText("AW1-" + key, { exact: false }),
    ).toBeVisible()
    await fit(p)
    await field(dialog(p), "evidence").fill("Signed cycle " + key)
    await dialog(p).getByRole("checkbox").check()
    await save(p, "确认送审")
    await expect(p.locator(".run-bill")).toHaveCount(2)
    await expect(p.locator(".run-bill .badge").first()).toHaveText("待复核")
    const run = p.url(),
      number = (await p.locator("h1").innerText()).trim()
    const usd = p.locator(".run-bill").filter({ hasText: "USD" })
    await expect(usd).toContainText(party)
    await fit(p)
    await usd.getByRole("link").click()
    await expect(p.locator(".bill-tag")).toHaveText("待复核")
    await expect(button(p, "复核并入账")).toHaveCount(0)
    await peer.goto(p.url())
    await open(peer, "复核并入账")
    await save(peer, "复核并入账")
    await expect(peer.locator(".bill-tag")).toHaveText("已开立")
    const paper = await printedPage(peer)
    expect(paper).not.toContain("Signed cycle")
    expect(paper).not.toContain(number)
    await link(p, "制单批次 " + number).click()
    await expect(p).toHaveURL(run)
    await expect(usd).toContainText("已开立")
    await expect(usd).toContainText("未结")
    await expect(p.locator(".run-bill").filter({ hasText: "JPY" })).toContainText("未入账")
    expect((await currentRecord(p, "/charges/" + main.id)).state).toBe("invoiced")
    expect((await currentRecord(p, "/charges/" + jpy.id)).state).toBe("estimated")
    await button(p, "刷新进度").click()
    await expect(p.locator(".run-original")).toContainText("Signed cycle " + key)
    await p.goto("/bill-runs?view=history")
    await p.getByLabel("搜索制单批次").fill(number)
    await expect(p.locator(".run-history-row")).toHaveCount(1)
    await fit(p)
    await p.locator(".run-history-row").click()
    await link(p, "继续制单").click()
    await expect(p.locator(".run-excluded")).toBeVisible()
    await expect(p.locator(".run-line")).toHaveCount(0)
  } finally {
    await peer.close()
  }
})

test("Keep a stale draft selection visible and show how to refresh it in English", async ({
  page: p,
  add,
}) => {
  const key = unique(),
    { main } = await setUp(add, key)
  await p.goto("/bill-runs?party=" + key + "&grouping=job")
  await expect(p.locator(".run-group")).toHaveCount(3)
  await p.locator(".lang").click()
  await p.getByLabel("Select all available charges on this page").check()
  await button(p, "Preview drafts").click()
  await field(dialog(p), "evidence").fill("Cycle 14")
  await add("bills", {
    issue_on: day(),
    due_on: day(15),
    lines: [{ charge: main.id, version: main.version, amount: "1500.00" }],
  })
  await button(dialog(p), "Create drafts").click()
  await expect(dialog(p).getByRole("alert")).toContainText("Refresh the list")
  await button(dialog(p), "Cancel").click()
  await expect(p.locator(".run-line.picked")).toHaveCount(3)
  await button(p, "Find charges").click()
  await expect(p.locator(".run-line")).toHaveCount(2)
  await p.getByLabel("Select all available charges on this page").check()
  await button(p, "Preview drafts").click()
  await field(dialog(p), "evidence").fill("Cycle 14 amended")
  await save(p, "Create drafts")
  await expect(p.locator(".run-bill .badge").first()).toHaveText("Draft")
  await expect(p.locator(".run-original")).toContainText("Cycle 14 amended")
  await p.setViewportSize({ width: 375, height: 824 })
  await fit(p)
})
