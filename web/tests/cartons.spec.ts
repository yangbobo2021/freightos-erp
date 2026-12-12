// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  open,
  field,
  fill,
  save,
  lookup,
  button,
  dialog,
  fit,
  colleague,
  peerAccess,
} from "./support"
import { setupSite } from "./warehouse"

test("reserve a release, scan a wave and rotate its carton layout", async ({
  page: p,
  add,
  browser,
}) => {
  const { id, product, contract, pick, bin } = await setupSite(add)
  await bin("pack", "K")
  await bin("stage", "G")
  await bin("returns", "X")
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
    const carton = (await p.locator("h1").innerText()).match(/CTN\d+/)![0]
    const seal = "SEAL-" + id
    await open(p, "扫码装箱", {
      carton,
      tote: "T" + id,
      scan: id,
      quantity: "4",
      station: "K" + id,
      at: at(14),
      ...instruction,
    })
    await lookup(p, "item", id)
    await fit(p)
    await save(p)
    await expect(p.locator(".packing-legend")).toContainText("4 / 4")
    await open(p, "称重封箱", { carton, seal, actual: "5", at: at(15), ...instruction })
    await save(p)
    await open(p, "整箱集货", {
      carton,
      seal,
      source: "K" + id,
      target: "G" + id,
      at: at(16),
      ...instruction,
    })
    await lookup(p, "stage", "G" + id)
    await save(p)
    const vehicle = "Van-" + id
    await manager.goto(orderLink)
    await open(manager, "出货复核", { vehicle, at: at(17), packages: "1", weight: "5", ...instruction })
    await field(dialog(manager), "decision").selectOption("approve")
    await save(manager)
    await p.reload()
    await open(p, "装载核对", { vehicle, carton, seal, source: "G" + id, at: at(18), ...instruction })
    await save(p)
    await p.goto(orderLink)
    await open(p, "交运出库", { vehicle, handover: id, at: at(19), ...instruction })
    await save(p)
    await open(p, "登记签收", { day: day(), signer: "Main shop", ...instruction })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已交付")
    await open(p, "申请退换", {
      reference: "RQ" + id,
      due: day(4),
      "items-0-quantity": "2",
      ...instruction,
    })
    await field(dialog(p), "remedy").selectOption("inspect")
    await field(dialog(p), "cause").selectOption("change")
    await lookup(p, "items-0-line", carton)
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待授权")
    const claim = p.url()
    await manager.goto(claim)
    await open(manager, "核准退货", instruction)
    await field(dialog(manager), "decision").selectOption("accept")
    await save(manager)
    await p.reload()
    const receiptTime = day() + "T00:00"
    await open(p, "点收退货", {
      carton,
      scan: id,
      quantity: "2",
      target: "X" + id,
      at: receiptTime,
      reference: "IN" + id,
      ...instruction,
    })
    await lookup(p, "item", carton)
    await lookup(p, "bin", "X" + id)
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("收货与处置")
    await manager.reload()
    await open(manager, "建议分级")
    await lookup(manager, "receipt", id)
    await button(dialog(manager), "查看方案").click()
    await expect(dialog(manager)).toContainText("隔离待核")
    await button(dialog(manager), "核对方案").click()
    await field(dialog(manager), "grade").selectOption("restock")
    await fill(dialog(manager), { scan: id, target: "P" + id, at: receiptTime, ...instruction })
    await lookup(manager, "bin", "P" + id)
    await save(manager)
    await open(manager, "结束收货", instruction)
    await save(manager)
    await p.reload()
    await expect(p.locator("h1 .badge")).toHaveText("已结案")
    await fit(p)
  } finally {
    await manager.close()
  }
})
