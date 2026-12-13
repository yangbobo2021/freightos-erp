// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, save, fill, field, button, lookup, dialog, fit, link } from "./support"
import { day } from "../src/labels"
import { house, portal } from "./client"

test("ask for papers and return the first version before recording a new original", async ({
  page: p,
  browser,
  add,
}) => {
  const { customer, job, identity } = await house(add)
  const guest = await portal(browser, add, customer.id, ["track", "documents"], [job.id])
  try {
    await p.goto("/work/client-papers")
    await open(p, "请求客户补件", { due: day(2), message: "Confirm your packing list" })
    await lookup(p, "shipment", job.number)
    await lookup(p, "access", "Sea State " + identity)
    await field(dialog(p), "kind").selectOption("packing")
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("等客户交件")
    await guest.setViewportSize({ width: 360, height: 760 })
    await link(guest, job.number).click()
    await link(guest, "本票补件").click()
    await guest.locator(".cm-entry").click()
    await expect(guest.locator("main")).toContainText("Confirm your packing list")
    await fit(guest)
    const send = async (n: number) => {
      await open(guest, "提交文件")
      await field(dialog(guest), "file").setInputFiles({
        name: "packing-" + n + ".txt",
        mimeType: "text/plain",
        buffer: Buffer.from("Packages: " + n + "\nWeight: 220"),
      })
      await fill(dialog(guest), { note: "For job " + identity })
      await save(guest, "提交文件")
      await expect(guest.locator(".cm-result")).toHaveText("货代核收中")
      await fit(guest)
      await p.reload()
      await expect(p.locator("h1 .badge")).toHaveText("待核收")
      await expect(p.locator(".work-board")).toContainText("packing-" + n + ".txt")
    }
    await send(119)
    await open(p, "核收客户文件", { message: "Please confirm 120 cartons" })
    await field(dialog(p), "decision").selectOption("return")
    await save(p)
    await button(guest, "刷新").click()
    await expect(guest.locator(".cm-result")).toHaveText("待补正")
    await expect(guest.locator("main")).toContainText("Please confirm 120 cartons")
    await send(120)
    await open(p, "核收客户文件", { message: "Revised original collected" })
    await field(dialog(p), "decision").selectOption("accept")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已核收")
    await button(guest, "刷新").click()
    await expect(guest.locator(".cm-result")).toHaveText("已核收")
    await expect(guest.locator("main")).toContainText("Revised original collected")
    await expect(guest.locator("main")).toContainText("packing-119.txt")
    await expect(guest.locator("main")).toContainText("packing-120.txt")
    await fit(guest)
    await p.locator('.work-board a[href^="/documents/"]').first().click()
    await expect(p.locator("main")).toContainText("packing-120.txt")
    await expect(field(p, "packages")).toHaveValue("120")
  } finally {
    await guest.close()
  }
})
