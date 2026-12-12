// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, dialog, save, field, button, fill, fit, unique } from "./support"

test("preserve the currency scale across a JPY quote preview, KWD fee and approved offer", async ({
  page: p,
  add,
}) => {
  const customer = await add("customers", { name: "Money " + unique() })
  await p.goto("/customers/" + customer.id)
  await button(p, "新建报价").click()
  const form = dialog(p)
  await fill(form, {
    origin: "CNSHA",
    destination: "JPTYO",
    carrier: "North Line",
    quantity: "3",
    buy: "1.345",
    sell: "2.500",
  })
  await field(form, "currency").selectOption("JPY")
  await button(form, "加一项费用").click()
  await fill(form, { "fee-0-item": "Service", "fee-0-buy": "0", "fee-0-sell": "2.001" })
  await field(form, "fee-0-basis").selectOption("job")
  await field(form, "fee-0-currency").selectOption("KWD")
  await expect(form.locator(".price-totals")).toContainText("KWD 2.001")
  await expect(form.locator(".price-totals")).toContainText("JPY 8")
  await expect(form.locator(".price-totals")).not.toContainText("JPY 8.00")
  await save(p, "保存")
  await button(p, "批准报价").click()
  await save(p)
  await expect(p.locator(".prose")).toContainText("KWD 2.001")
  await expect(p.locator(".prose")).toContainText("JPY 8")
  await fit(p)
})
