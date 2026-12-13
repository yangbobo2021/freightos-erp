// SPDX-FileCopyrightText: 2026 yangbobo2021
import { readFileSync } from "node:fs"
import { expect } from "@playwright/test"
import { test, colleague, peerAccess, dialog, button, open, save, fill, fit, field } from "./support"
import { loadedBarge, terminalEvents, evidence, containerId } from "./river"

test("download the handling roster, apply terminal responses and verify a pickup", async ({
  page: p,
  browser,
  add,
}) => {
  const peer = await colleague(browser, add, "manager")
  try {
    const { run, s } = await loadedBarge(p, add, await peerAccess(peer))
    await p.goto(run.link)
    const pending = p.waitForEvent("download")
    await p.getByText("箱务回件模板", { exact: true }).click()
    const data = readFileSync(await (await pending).path(), "utf8")
    expect(data).toContain(containerId(s.id))
    await open(p, "核对箱务回件")
    await field(dialog(p), "source").setInputFiles({
      name: "events.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(terminalEvents(data)),
    })
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p).getByRole("table", { name: "逐行结果" }).getByRole("row")).toHaveCount(11)
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), evidence)
    await save(p)
    const handling = p.getByRole("table", { name: "提送预报" })
    await expect(handling).toContainText("已受理")
    await handling.getByRole("row").filter({ hasText: "提箱上船" }).getByRole("link").first().click()
    await expect(p.locator("h1 .badge")).toHaveText("已受理")
    await p.setViewportSize({ width: 390, height: 844 })
    await expect(p.getByRole("table", { name: "凭据历史" })).toContainText("R1")
    await open(p, "查询状态")
    await expect(field(dialog(p), "box")).toHaveValue(containerId(s.id))
    await expect(field(dialog(p), "visit")).toHaveValue("CALL1" + s.id)
    await fit(p)
  } finally {
    await peer.close()
  }
})
