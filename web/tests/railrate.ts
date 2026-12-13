// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { type Add, open, dialog, lookup, field, save, peerAccess, currentRecord } from "./support"
import { railway, afterHours, verification, handoff } from "./rail"

export async function stationReceipt(p: Page, add: Add, lead: Page) {
  const setup = await railway(add, await peerAccess(lead))
  const unit = "PX" + setup.id
  await setup.wagon("PX")
  await p.goto("/work/rail-stays")
  const origin = afterHours(-56).slice(0, 16)
  await open(p, "登记在站占用", {
    reference: "ARR" + setup.id,
    location: "Storage",
    placed: origin,
    ...verification,
  })
  await field(dialog(p), "purpose").selectOption("empty")
  await dialog(p).getByLabel("实际送达时刻 · 时区").selectOption("+00:00")
  await lookup(p, "event", unit)
  await lookup(p, "operator", setup.carrier.number)
  await save(p, "保存")
  await expect(p.locator("h1 .badge")).toHaveText("在站计时")
  const url = new URL(p.url()).pathname
  const stay = await currentRecord(p, url)
  const released = await add(
    url.slice(1) + "/release",
    {
      ...handoff(-20, "EXIT" + setup.id),
      at: new Date(Date.parse(origin + "Z") + 36 * 3600000).toISOString(),
    },
    stay.version,
  )
  await setup.accept(released)
  return { setup, unit, stay: released }
}
