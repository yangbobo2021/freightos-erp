// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  open,
  save,
  fill,
  field,
  dialog,
  fit,
  lookup,
  button,
  colleague,
  peerAccess,
} from "./support"
import { garage, inMinutes, fileEvidence } from "./road"

test("match fleet fuel purchases to readings and post the approved supplier payable", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  try {
    const f = await garage(add, await peerAccess(manager))
    const at = inMinutes(-100)
    const vendor = await add("customers", { name: "Fuels " + f.id })
    await add(
      f.asset.link.slice(1) + "/read",
      { km: "50160", fuel: "diesel", energy: "32.05", at, ...fileEvidence },
      f.asset.version,
    )
    const data = [
      "reference,asset,at,fuel,quantity,amount",
      "REF-" + f.id + ",A" + f.id + "," + at + ",diesel,32.05,51.28",
    ].join("\n")
    const end = new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/London" }).format(new Date())
    await p.goto("/work/fleet-energy")
    await open(p, "匹配能源交易", { invoice: "E-" + f.id, start: day(-4), end, amount: "51.28" })
    await lookup(p, "fleet", f.id)
    await lookup(p, "vendor", vendor.number)
    await field(dialog(p), "currency").selectOption("GBP")
    await field(dialog(p), "data").setInputFiles({
      name: "purchases.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(data),
    })
    await expect(field(dialog(p), "data-text")).toHaveValue(data)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("GBP 51.28")
    await expect(dialog(p).getByRole("table", { name: "读数匹配" })).toContainText("0.3205")
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), fileEvidence)
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    await manager.goto(p.url())
    await open(manager, "复核能源账单", fileEvidence)
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await p.reload()
    await open(p, "登记能源应付", { due: day(8), ...fileEvidence })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已开账")
    await p.setViewportSize({ width: 390, height: 844 })
    await fit(p)
    await p.locator('.work-block a[href^="/charges/"]').first().click()
    await expect(button(p, "登记付款")).toBeVisible()
    await expect(p.locator("main")).toContainText("51.28")
    await p.getByRole("link", { name: /来源单据/ }).click()
    await open(p, "提出能源异议", { reference: "D-" + f.id, ...fileEvidence })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("异议中")
    await manager.reload()
    await open(manager, "处理能源异议", fileEvidence)
    await field(dialog(manager), "decision").selectOption("cancel")
    await save(manager)
    await expect(manager.locator("h1 .badge")).toHaveText("已撤销")
  } finally {
    await manager.close()
  }
})
