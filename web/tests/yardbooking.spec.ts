// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, lookup, fill, field, dialog, save, button, fit } from "./support"
import { hour, evidence } from "./river"
import { terminal } from "./yard"

test("reserve scales with the dock and replace the complete appointment", async ({ page: p, add }) => {
  const { id, details, code } = await terminal(add)
  await p.goto("/work/yard-visits")
  await open(p, "比较预约时段", { ...details, earliest: hour(5), latest: hour(7) })
  await lookup(p, "yard", code)
  await lookup(p, "customer", "Book Club " + id)
  await field(dialog(p), "vehicle").selectOption("rigid")
  await field(dialog(p), "service").selectOption("unload")
  await field(dialog(p), "weighing").selectOption("pair")
  const compare = async (action: string) => {
    for (const k of ["最早进闸", "最晚离场"])
      await dialog(p)
        .getByLabel(k + " · 时区")
        .selectOption("+00:00")
    await button(dialog(p), "查看方案").click()
    const steps = dialog(p).getByRole("table", { name: "预约衔接 · 场站时间" }).first()
    await expect(steps).toContainText("入场过磅")
    await expect(steps).toContainText("出场过磅")
    await button(dialog(p), "核对方案").first().click()
    await fill(dialog(p), evidence)
    await save(p, action)
  }
  await compare("保存")
  await expect(p.locator("h1 .badge")).toHaveText("已预约")
  await p.setViewportSize({ width: 390, height: 844 })
  await open(p, "比较改约", { earliest: hour(12), latest: hour(14) })
  await compare("确认")
  const timeline = p.getByRole("table", { name: "预约历次占用" })
  await expect(timeline).toContainText("历史")
  await expect(timeline).toContainText("生效")
  await expect(timeline.locator("tbody tr")).toHaveCount(10)
  await fit(p)
})
