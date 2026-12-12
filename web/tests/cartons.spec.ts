// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, open, fill, save, lookup, button, dialog, fit, colleague, peerAccess } from "./support"
import { setupSite } from "./warehouse"

test("reserve a release, scan a wave and rotate its carton layout", async ({
  page: p,
  add,
  browser,
}) => {
  const { id, product, contract, pick, bin } = await setupSite(add)
  await bin("pack", "K")
  const at = (h: number) => day(-1) + "T" + h + ":00"
  const instruction = { evidence: "Warehouse inspection" }
  const receipt = await add("work/stock-opening/0/new", {
    contract: contract.id,
    reference: id,
    at: at(11) + "+08:00",
    items: [{ product: product.id, bin: pick.id, batch: id, quantity: 4 }],
    ...instruction,
  })
  const manager = await colleague(browser, add, "manager")
  try {
    const approve = await peerAccess(manager)
    await approve(
      receipt.link.slice(1) + "/review",
      { decision: "accept", ...instruction },
      receipt.version,
    )
    await add("work/box-types/0/new", {
      contract: contract.id,
      code: "BX-" + id,
      length: 1200,
      width: 900,
      height: 920,
      outer_length: 1210,
      outer_width: 910,
      outer_height: 930,
      tare: 1,
      limit: 15,
      ...instruction,
    })
    await add("work/pack-rules/0/new", {
      product: product.id,
      length: 560,
      width: 840,
      height: 450,
      stack: true,
      ...instruction,
    })
    await p.goto("/work/outbound")
    await open(p, "新增出货指令", {
      reference: id,
      channel: "Retail",
      recipient: "Main shop",
      destination: "CNHGH",
      address: "West gate",
      carrier: "Line",
      service: "Express",
      release_after: at(12),
      due: day(2) + "T11:00",
      "items-0-line": "L1",
      "items-0-quantity": "4",
      evidence: "Book order",
    })
    await lookup(p, "contract", id)
    await lookup(p, "items-0-product", id)
    await save(p, "保存")
    const choose = async () => {
      await button(dialog(p), "查看方案").click()
      await button(dialog(p).locator(".work-choice").first(), "核对方案").click()
      await fill(dialog(p), { evidence: "Warehouse confirmed" })
    }
    await open(p, "多仓分配建议")
    await choose()
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已分配")
    const orderLink = p.url()
    await p.goto("/work/pick-waves")
    await open(p, "规划拣选路线")
    await lookup(p, "contract", id)
    await lookup(p, "pack", "K" + id)
    await choose()
    await lookup(p, "worker", "lin.test")
    await save(p, "保存")
    await open(p, "扫码拣货", {
      bin: "P" + id,
      target: "K" + id,
      scan: id,
      quantity: "4",
      tote: "T" + id,
      at: at(13),
      evidence: "Pick",
    })
    await lookup(p, "step", id)
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("完成")
    await p.goto(orderLink)
    await open(p, "智能分箱")
    await choose()
    await save(p)
    await p.locator('a[href^="/work/cartons/"]').first().click()
    await expect(p.locator(".packing-solid")).toHaveCount(4)
    const polygon = p.locator(".packing-solid polygon").first()
    const before = await polygon.getAttribute("points")
    await button(p, "向右旋转").click()
    await expect(polygon).not.toHaveAttribute("points", before!)
    await button(p, "俯视").click()
    await expect(button(p, "立体")).toBeVisible()
    await button(p, "立体").click()
    await fit(p)
    if (process.env.PORTFOLD_SCREENSHOTS)
      await p.screenshot({ path: "../.local/packing-screen.jpg", quality: 80 })
    await p.setViewportSize({ width: 390, height: 844 })
    await expect(p.locator(".rail")).not.toBeInViewport()
    await button(p, "向左旋转").click()
    await expect(polygon).toHaveAttribute("points", before!)
    await fit(p)
    if (process.env.PORTFOLD_SCREENSHOTS)
      await p.screenshot({ path: "../.local/packing-small.jpg", quality: 80 })
  } finally {
    await manager.close()
  }
})
