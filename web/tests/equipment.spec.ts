// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  open,
  fill,
  lookup,
  button,
  field,
  dialog,
  save,
  fit,
  colleague,
  peerAccess,
} from "./support"
import { setupSite } from "./warehouse"

test("verify handheld ticket scans on a phone without submitting on Enter", async ({
  page: p,
  add,
  browser,
}) => {
  const { contract, id, warehouse, product, pick } = await setupSite(add)
  const initial = await add("work/stock-opening/0/new", {
    contract: contract.id,
    reference: id,
    at: day(-1) + "T09:30:00+08:00",
    items: [{ product: product.id, bin: pick.id, quantity: 6, batch: id }],
    evidence: "Physical opening",
  })
  const supervisor = await colleague(browser, add, "manager")
  const handler = await colleague(browser, add, "handler")
  try {
    const approve = await peerAccess(supervisor)
    await approve(
      initial.link.slice(1) + "/review",
      { decision: "accept", evidence: "Verified" },
      initial.version,
    )
    await add("work/handling-channels/0/new", {
      warehouse: warehouse.id,
      code: "RF" + id,
      name: "Mobile",
      kind: "rf",
      weight: 8,
      evidence: "Local",
    })
    const worker = (await (await handler.request.get("/api/session/")).json()).user.username
    await p.goto("/work/handling-jobs")
    await open(p, "分配搬运任务", { quantity: "3", due: day(1) + "T10:00", evidence: "Ticket on file" })
    await lookup(p, "channel", "RF" + id)
    await lookup(p, "worker", worker)
    await lookup(p, "position", "P" + id)
    await lookup(p, "target", "S" + id)
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("已排队")
    const path = new URL(p.url()).pathname
    await button(p, "单据与打印").click()
    const ticket = p.locator('svg[role="img"][aria-label^="MH"]').first()
    await expect(ticket.locator("rect").first()).toBeVisible()
    const code = await ticket.getAttribute("aria-label")
    await handler.setViewportSize({ width: 375, height: 820 })
    await handler.goto("/")
    await expect(handler.locator(".station-view")).toBeVisible()
    await handler.locator('a[href="' + path + '"]').click()
    await expect(handler.locator("h1 .badge")).toHaveText("已排队")
    await fit(handler)
    await open(handler, "扫码确认到位")
    const form = dialog(handler)
    await field(form, "job").focus()
    for (const [key, v] of [
      ["job", code!],
      ["source", "P" + id],
      ["scan", id],
      ["target", "S" + id],
    ]) {
      await expect(field(form, key)).toBeFocused()
      await handler.keyboard.type(v)
      await handler.keyboard.press("Enter")
    }
    await expect(field(form, "quantity")).toBeFocused()
    await fill(form, { quantity: "3", evidence: "Units checked" })
    await save(handler)
    await expect(handler.locator("h1 .badge")).toHaveText("已过账")
    await fit(handler)
    await p.reload()
    await expect(p.locator("h1 .badge")).toHaveText("已过账")
  } finally {
    await handler.close()
    await supervisor.close()
  }
})
