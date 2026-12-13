// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, colleague, button, dialog, save, open, fill, fit, field, currentRecord } from "./support"
import { connected, release } from "./office"
import { utc } from "./river"
import { day } from "../src/labels"

test("Partner air pre-alert binds the external AWB and two confirmed allocations to one local house", async ({
  page,
  add,
  browser,
}) => {
  const { a, b, source, client } = await connected(page, add)
  const route = { mode: "air", direction: "export", origin: "CNPVG", destination: "USLAX" }
  const master = await a("consols", {
    ...route,
    mbl: "951-12345675",
    carrier: "Test Line",
    vessel: "B777",
    voyage: "PL304",
    etd: day(1),
    eta: day(3),
  })
  const freight = { weight: "240", volume: "3.6" }
  await a("shipments", {
    ...route,
    ...freight,
    hbl: "TEST-HA1",
    goods: "Coffee",
    shipper: "Brew A",
    consignee: "Brew B",
    quantity: 1,
    equipment: "LOOSE",
    packages: 10,
    customer: client.id,
    consol: master.id,
  })
  const file = await a("work/air-files/0/new", {
    consol: master.id,
    prealert: "Partner packet",
    origin_agent: "PVG",
    destination_agent: "LAX",
    pieces: 10,
    ...freight,
  })
  for (const [i, code] of ["PL304", "PL305"].entries()) {
    const f = await a("work/flights/0/new", {
      origin: "PVG",
      destination: "LAX",
      carrier: "Test Line",
      aircraft: "B777",
      code,
      cutoff: utc(16 + 24 * i),
      depart: utc(26 + 24 * i),
      arrive: utc(38 + 24 * i),
      reference: "Alliance",
      pieces: 14,
      weight: "280",
      volume: "5.6",
    })
    const view = await currentRecord(page, file.link, source.id)
    const house = view.content.extra.houses[0]
    await a(
      file.link.slice(1) + "/request",
      {
        allocations: [{ house: String(house.id), pieces: 5, volume: "1.8", weight: "120" }],
        flights: [{ flight: f.id }],
        request_ref: code,
        confirmation: "confidential origin confirmation",
        recorded: true,
      },
      view.version,
    )
  }
  const p = await colleague(browser, a, "ops"),
    reviewer = await colleague(browser, a, "manager"),
    r = await colleague(browser, b, "ops")
  try {
    await release(p, reviewer, master.number)
    await r.goto("/handover/in")
    await r.getByRole("link", { name: "查看交接" }).click()
    await expect(r.locator("main")).toContainText("PL305")
    await expect(r.locator("main")).not.toContainText("confidential")
    await open(r, "核对接收")
    await field(dialog(r), "method").selectOption("air")
    await button(dialog(r), "客户").first().click()
    await dialog(r).locator(".picker button").filter({ hasText: "目的港客户乙" }).click()
    await button(dialog(r), "预览接收").click()
    await expect(dialog(r)).toContainText("2 批")
    await field(dialog(r), "checked").check()
    await fill(dialog(r), { evidence: "Checked the confirmed allocations" })
    await save(r, "确认接收")
    await expect(r.getByRole("heading", { name: /已接收/ })).toBeVisible()
    await r.setViewportSize({ width: 390, height: 844 })
    await fit(r)
    await expect(r.getByRole("link", { name: /^AB/ })).toHaveCount(2)
    await r.getByRole("link", { name: /^AF/ }).click()
    await expect(r.locator("main")).toContainText("951-12345675")
    await expect(r.locator("main")).toContainText("TEST-HA1")
  } finally {
    await p.close()
    await reviewer.close()
    await r.close()
  }
})
