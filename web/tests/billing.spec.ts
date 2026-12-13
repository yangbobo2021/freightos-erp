// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  link,
  field,
  dialog,
  fill,
  open,
  save,
  fit,
  unique,
  colleague,
  type Add,
} from "./support"
import { day } from "../src/labels"

async function sample(add: Add, party: string) {
  const customer = await add("customers", { name: party, terms_days: 20, address: "Harbour Road 10" })
  const charges = []
  for (const [reference, amount] of [
    ["H1", "153.20"],
    ["H2", "329.81"],
  ]) {
    const job = await add("shipments", {
      origin: "CNSHA",
      destination: "NLRTM",
      hbl: party + "-" + reference,
      customer: customer.id,
      equipment: "20GP",
      quantity: 1,
    })
    charges.push(
      await add("charges", {
        shipment: job.id,
        party,
        amount,
        item: "Delivery " + reference,
        currency: "EUR",
        direction: "AR",
      }),
    )
  }
  return charges
}

test("group shipments and review a bilingual bill before posting", async ({ page: p, add, browser }) => {
  const token = unique(),
    party = "Korn " + token
  const fees = await sample(add, party)
  await p.goto("/charges/" + fees[0].id)
  await link(p, "合并制单").click()
  await p.locator(".bill-candidate").filter({ hasText: party }).click()
  await expect(field(p, "due_on")).toHaveValue(day(20))
  await expect(field(p, "address")).toHaveValue("Harbour Road 10")
  await button(p, "添加同组费用").click()
  await dialog(p)
    .getByLabel(/Delivery H2/)
    .check()
  await button(dialog(p), "加入账单 · 1").click()
  await fill(p, {
    "gross-1": "333.90",
    "tax-1": "33.90",
    reference: "AR-" + token,
    memo: "Terms agreed",
    evidence: "INTERNAL-01",
  })
  await fill(p, { "reason-1": "INTERNAL surcharge approval" })
  await expect(p.locator(".bill-recap")).toContainText("EUR 487.10")
  await p.setViewportSize({ width: 375, height: 830 })
  await fit(p)
  await p.getByLabel("保存后送交他人复核").check()
  await button(p, "保存并送审").click()
  await expect(p.locator(".bill-tag")).toHaveText("待复核")
  await expect(button(p, "复核并入账")).toHaveCount(0)
  const url = p.url()
  await fit(p)
  const manager = await colleague(browser, add, "accountant")
  try {
    await manager.goto("/bills?view=pending")
    await manager
      .locator("tbody tr")
      .filter({ hasText: party })
      .getByText(party, { exact: true })
      .click()
    await open(manager, "退回修改", { reason: "Missing POD" })
    await save(manager, "退回修改")
    await p.reload()
    await expect(p.getByRole("alert")).toContainText("Missing POD")
    await link(p, "修订账单").click()
    await fill(p, { evidence: "INTERNAL POD 2" })
    await p.getByLabel("保存后送交他人复核").check()
    await button(p, "保存并送审").click()
    await expect(p.locator(".bill-tag")).toHaveText("待复核")
    await manager.goto(url)
    await open(manager, "复核并入账")
    await save(manager, "复核并入账")
    await expect(manager.locator(".bill-tag")).toHaveText("已开立")
    await expect(manager.locator(".bill-facts")).toContainText("EUR 487.10")
    await manager.emulateMedia({ media: "print" })
    const body = await manager.locator("body").innerText()
    for (const word of [
      "Freight bill",
      party,
      "Terms agreed",
      "Delivery H1",
      "Delivery H2",
      "33.90",
      "EUR 487.10",
      "Harbour Road 10",
    ])
      expect(body).toContain(word)
    for (const word of ["INTERNAL", "329.81", "Missing POD"]) expect(body).not.toContain(word)
    await manager.emulateMedia({ media: "screen" })
    await manager.getByLabel("账单版本").selectOption("1")
    await expect(manager.locator(".bill-tag")).toHaveText("已退回")
    await expect(manager.locator(".bill-page")).toContainText("INTERNAL-01")
    await manager.getByLabel("账单版本").selectOption("2")
    await link(manager, "对账与核销").click()
    await expect(manager.locator(".statement")).toContainText("487.10")
    await p.goto("/charges/" + fees[0].id)
    await p.locator('a[href^="/bills/"]').first().click()
    await expect(p).toHaveURL(url)
    await expect(p.locator(".bill-tag")).toHaveText("已开立")
    await fit(p)
  } finally {
    await manager.close()
  }
})
