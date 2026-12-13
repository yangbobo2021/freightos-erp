// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, colleague, button, dialog, save, open, field, fit } from "./support"
import { connected, release } from "./office"

test("Two-house packet stays private until review and retains the receiver's return", async ({
  page,
  add,
  browser,
}) => {
  const { a, b, client } = await connected(page, add)
  const route = { mode: "ocean", direction: "export", origin: "CNSHA", destination: "USLAX" }
  const master = await a("consols", {
    ...route,
    carrier: "Sea Shore",
    mbl: "MBL-X1",
    vessel: "Pioneer",
    voyage: "815A",
    etd: "2028-12-21",
    eta: "2029-01-08",
    notes: "不公开的内部批注",
  })
  for (const hbl of ["HB-01", "HB-02"])
    await a("shipments", {
      ...route,
      hbl,
      goods: "螺丝",
      shipper: "上海五金",
      consignee: "出口商甲",
      reference: "PO-不共享",
      quantity: 1,
      equipment: "20GP",
      packages: 100,
      weight: 250,
      volume: 7.5,
      customer: client.id,
      consol: master.id,
    })
  const p = await colleague(browser, a, "ops"),
    mgr = await colleague(browser, a, "manager"),
    r = await colleague(browser, b, "ops")
  try {
    await release(p, mgr, master.number)
    await expect(button(p, "核准并发布")).toHaveCount(0)
    await r.setViewportSize({ width: 390, height: 844 })
    await r.goto("/handover/in")
    await r.getByRole("link", { name: "查看交接" }).click()
    await expect(r.locator(".xl-house")).toHaveCount(2)
    await expect(r.locator("main")).not.toContainText("不共享")
    await expect(r.locator("main")).not.toContainText("不公开")
    await expect(r.locator("main")).toContainText("HB-02")
    await fit(r)
    await open(r, "退回发件方", { evidence: "私有核查说明" })
    await field(dialog(r), "result").selectOption("cargo")
    await save(r, "退回发件方")
    await mgr.reload()
    await expect(mgr.locator("main")).toContainText("货物或数量不符")
    await expect(mgr.locator("main")).not.toContainText("私有核查说明")
    await button(mgr, "准备更正").click()
    await button(dialog(mgr), "生成草稿").click()
    await expect(mgr.getByRole("heading", { name: /v2/ })).toBeVisible()
    await open(mgr, "撤稿", { evidence: "核对后再交接" })
    await save(mgr, "撤稿")
    await expect(mgr.getByRole("heading", { name: /已撤稿/ })).toBeVisible()
  } finally {
    await p.close()
    await mgr.close()
    await r.close()
  }
})
