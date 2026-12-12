// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  button,
  colleague,
  dialog,
  field,
  fill,
  fit,
  lookup,
  open,
  save,
  test,
  unique,
  peerAccess,
} from "./support"
import { prepareEntry } from "./customs"

test("prepare, reconcile, return and approve a versioned customs invoice", async ({
  page: p,
  add,
  browser,
}) => {
  const key = unique()
  const manager = await colleague(browser, add, "manager")
  try {
    const { job, doc } = await prepareEntry(add, await peerAccess(manager), key)
    await p.goto("/work/entries")
    await open(p, "按单票准备")
    await lookup(p, "shipment", job.number)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("GB · 进口")
    await button(dialog(p), "核对方案").first().click()
    await expect(field(dialog(p), "flow")).toHaveValue("import")
    await fill(dialog(p), {
      procedure: "TEST",
      office: "TestHQ",
      declarant: "River",
      declarant_id_code: "A1",
      party_id_code: key,
      named_place: "Shanghai",
      transport: "Transport-" + key,
      due: day(4),
      evidence: "Entry authority",
    })
    await field(dialog(p), "representation").selectOption("direct")
    await save(p, "保存")
    await open(p, "智能匹配发票")
    await lookup(p, "document", doc.number)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("对上 1 / 1 行")
    await button(dialog(p), "核对方案").click()
    await expect(field(dialog(p), "items-0-net")).toHaveValue("9.1")
    await fill(dialog(p), { evidence: "Confirmed" })
    await save(p)
    await expect(p.locator("main")).toContainText("CD-" + key)
    const url = p.url()
    for (const result of ["decline", "accept"]) {
      await open(p, "提交申报复核", { evidence: "Reconciled" })
      await save(p)
      await manager.goto(url)
      await open(manager, "复核申报", { evidence: result === "decline" ? "Revise office" : "Verified" })
      await field(dialog(manager), "decision").selectOption(result)
      await save(manager)
      await expect(manager.locator("h1 .badge")).toHaveText(result === "decline" ? "待更正" : "待递交")
      if (result === "decline") {
        await p.reload()
        await open(p, "修订表头", { office: "UPDATED", evidence: "Confirmed office" })
        await save(p)
      }
    }
    await expect(manager.locator("main")).toContainText("header.office")
    await manager.setViewportSize({ width: 390, height: 870 })
    await fit(manager)
  } finally {
    await manager.close()
  }
})
