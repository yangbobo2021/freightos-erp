// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, lookup, field, dialog, save, colleague, peerAccess, fit } from "./support"
import { railway, afterHours, verification } from "./rail"

test("follow an actual receipt through station release and a second operator's review", async ({
  page: p,
  add,
  browser,
}) => {
  const lead = await colleague(browser, add, "manager")
  try {
    const setup = await railway(add, await peerAccess(lead))
    const wagon = await setup.wagon("DW")
    const id = setup.id
    await p.goto("/work/rail-stays")
    await open(p, "登记在站占用", {
      reference: "P" + id,
      location: "Dock 4",
      placed: afterHours(-46).slice(0, 16),
      ...verification,
    })
    await field(dialog(p), "purpose").selectOption("empty")
    await dialog(p).getByLabel("实际送达时刻 · 时区").selectOption("+00:00")
    await lookup(p, "event", "DW" + id)
    await lookup(p, "operator", setup.carrier.number)
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("在站计时")
    await p.setViewportSize({ width: 390, height: 850 })
    await open(p, "登记交还", {
      at: afterHours(-15).slice(0, 16),
      reference: "E" + id,
      counterparty: "Wagon pool",
      ...verification,
    })
    await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待核交还")
    await fit(p)
    await lead.goto(p.url())
    await open(lead, "核实设备交还", verification)
    await field(dialog(lead), "decision").selectOption("accept")
    await save(lead)
    await expect(lead.locator("h1 .badge")).toHaveText("已核交还")
    await p.goto(wagon.link)
    await expect(p.getByRole("table", { name: "在站占用" })).toContainText("已核交还")
    await fit(p)
  } finally {
    await lead.close()
  }
})
