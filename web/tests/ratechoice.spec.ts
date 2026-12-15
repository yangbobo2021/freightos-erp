// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  unique,
  dialog,
  open,
  button,
  fit,
  save,
  currentRecord,
  colleague,
  peerAccess,
} from "./support"

test("sales compares eligible air offers in each currency and chooses the actual quote", async ({
  browser,
  add,
}) => {
  const ref = unique()
  const client = await add("customers", { name: "锦江进口 " + ref })
  const lane = {
    mode: "air",
    direction: "import",
    origin: "DEBER",
    destination: "CNPEK",
    category: "general",
    equipment: "LOOSE",
  }
  const rate = {
    ...lane,
    currency: "USD",
    basis: "chargeable",
    increment: "0.5",
    sell: "4",
    valid_from: day(-1),
    valid_until: day(21),
  }
  const offer = async (data: typeof rate & { carrier: string; transit_days: number; buy: string }) => ({
    ...(await add("rates", data)),
    carrier: data.carrier,
  })
  const slow = await offer({ ...rate, carrier: "Wait " + ref, transit_days: 6, buy: "1.00" })
  const quick = await offer({ ...rate, carrier: "Express " + ref, transit_days: 1, buy: "3.00" })
  const selected = await offer({ ...rate, carrier: "Value " + ref, transit_days: 3, buy: "2.10" })
  const euro = await offer({
    ...rate,
    carrier: "Direct " + ref,
    currency: "EUR",
    transit_days: 2,
    buy: "1.40",
  })
  await add("rates", {
    ...rate,
    carrier: "Export " + ref,
    direction: "export",
    transit_days: 1,
    buy: "0.10",
  })
  await add("rates", {
    ...rate,
    carrier: "Other lane " + ref,
    origin: "DEFRA",
    transit_days: 1,
    buy: "0.20",
  })
  const p = await colleague(browser, add, "sales")
  try {
    const sell = await peerAccess(p)
    const request = await sell("inbox", { subject: "空运进口 " + ref, body: "Air import BER to PEK" })
    await sell(
      "inbox/" + request.id + "/review",
      {
        customer: client.id,
        fields: {
          ...lane,
          packages: "9",
          weight: "100.25",
          volume: "0.60",
          quantity: "1",
          goods: "Samples",
          deliver_by: day(3),
        },
      },
      request.version,
    )
    const fast = await sell("briefs", { source: request.id, strategy: "speed" })
    const cost = await sell("briefs", { source: request.id, strategy: "cost" })
    const item = (carrier: string) => p.locator(".offer-option").filter({ hasText: carrier })
    await p.goto("/studio/" + fast.id)
    await expect(item(quick.carrier).locator(".offer-flag")).toHaveText("建议")
    await expect(item(euro.carrier).locator(".offer-flag")).toHaveText("建议")
    await expect(item(selected.carrier).locator(".offer-flag")).not.toHaveText("建议")
    await expect(p.locator(".offer-option.picked")).toHaveCount(0)
    await expect(button(p, "生成待审报价")).toHaveCount(0)
    await p.goto("/studio/" + cost.id)
    await expect(p.locator(".offer-list")).toHaveCount(2)
    await expect(p.locator(".offer-option")).toHaveCount(4)
    await expect(item(selected.carrier).locator(".offer-flag")).toHaveText("建议")
    await expect(item(euro.carrier).locator(".offer-flag")).toHaveText("建议")
    await expect(item(quick.carrier).locator(".offer-flag")).not.toHaveText("建议")
    await expect(item(slow.carrier).getByRole("button")).toBeDisabled()
    await expect(item(slow.carrier)).toContainText("超时")
    await expect(p.locator(".offer-option.picked")).toHaveCount(0)
    await expect(button(p, "生成待审报价")).toHaveCount(0)
    await expect(p.locator("main")).toContainText("各币种分别推荐")
    await p.setViewportSize({ width: 375, height: 850 })
    await fit(p)
    await item(euro.carrier).getByRole("button").click()
    await expect(p.locator(".offer-option.picked")).toContainText(euro.carrier)
    await item(selected.carrier).getByRole("button").click()
    await expect(p.locator(".offer-option.picked")).toContainText(selected.carrier)
    await expect(p.locator(".offer-option.picked")).toContainText("100.5")
    await open(p, "生成待审报价")
    const d = dialog(p)
    for (const token of [
      selected.carrier,
      selected.number,
      "USD 402.00",
      "USD 211.05",
      "USD 190.95",
      day(3),
    ])
      await expect(d).toContainText(token)
    await expect(d).not.toContainText(euro.carrier)
    await fit(p)
    await save(p)
    await expect(p.locator(".plan-state")).toHaveText("已执行")
    const chosen = await currentRecord(p, "/briefs/" + cost.id)
    expect(chosen.action).toBe("price-" + selected.id)
    const draft = await currentRecord(p, "/quotes/" + chosen.quote)
    expect(draft.carrier).toBe(selected.carrier)
    expect(draft.totals).toEqual({ USD: { buy: "211.05", sell: "402.00", margin: "190.95" } })
    expect(draft.customer).toBe(client.id)
    expect(draft.enquiry).toBe(request.id)
    expect((await currentRecord(p, "/briefs/" + fast.id)).quote).toBeNull()
  } finally {
    await p.close()
  }
})
