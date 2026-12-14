// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, colleague, button, dialog, save, open, fill, fit } from "./support"
import { connected, release } from "./office"

test("Receiver verifies matching local draft and creates the other job without revealing either", async ({
  page,
  add,
  browser,
}) => {
  const { a, b, client, buyer } = await connected(page, add)
  const lane = { mode: "multimodal", direction: "export", origin: "CNSHA", destination: "USLAX" }
  const group = await a("consols", {
    ...lane,
    carrier: "Joint Pacific",
    mbl: "IA-068",
    vessel: "Pacific Blue",
    voyage: "SEA-RD",
    etd: "2028-05-31",
    eta: "2028-06-30",
  })
  for (const hbl of ["JOINT-01", "JOINT-02"])
    await a("shipments", {
      ...lane,
      hbl,
      goods: "Cable",
      shipper: "From A",
      consignee: "To B",
      quantity: 1,
      equipment: "PALLET",
      packages: 5,
      weight: hbl === "JOINT-01" ? 200 : 300,
      volume: 4,
      customer: client.id,
      consol: group.id,
    })
  const local = await b("shipments", {
    ...lane,
    direction: "import",
    customer: buyer.id,
    hbl: "JOINT-01",
    quantity: 1,
    equipment: "PALLET",
  })
  const p = await colleague(browser, a, "ops"),
    reviewer = await colleague(browser, a, "manager"),
    r = await colleague(browser, b, "ops")
  try {
    await release(p, reviewer, group.number)
    await r.goto("/handover/in")
    await r.getByRole("link", { name: "查看交接" }).click()
    await open(r, "核对接收")
    const match = dialog(r).locator(".xl-matches button").filter({ hasText: local.number })
    await expect(match).toContainText("进口 · 待预报")
    await expect(dialog(r)).toContainText("新票保留待预报状态")
    await match.click()
    await button(dialog(r), "客户").first().click()
    await dialog(r).locator(".picker button").filter({ hasText: "目的港客户乙" }).click()
    await button(dialog(r), "预览接收").click()
    await expect(dialog(r)).toContainText("补全缺失项")
    await expect(dialog(r)).toContainText("新建待预报单票")
    await expect(dialog(r)).not.toContainText("待订舱")
    await fill(dialog(r), { evidence: "收方核实两票" })
    await save(r, "确认接收")
    await expect(r.getByRole("heading", { name: /已接收/ })).toBeVisible()
    await r.setViewportSize({ width: 390, height: 844 })
    await fit(r)
    await expect(r.getByRole("link", { name: "本地单票" })).toHaveCount(2)
    await r.getByRole("link", { name: "本地单票" }).first().click()
    await expect(r).toHaveURL(new RegExp("/shipments/" + local.id + "$"))
    await expect(r.locator("main")).toContainText("Cable")
    await reviewer.reload()
    await expect(reviewer.getByRole("heading", { name: /已接收/ })).toBeVisible()
    await expect(reviewer.locator("main")).not.toContainText("目的港客户乙")
  } finally {
    await p.close()
    await reviewer.close()
    await r.close()
  }
})
