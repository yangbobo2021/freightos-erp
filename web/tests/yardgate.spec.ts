// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { test, open, lookup, field, dialog, save, button, fit, colleague } from "./support"
import { hour, evidence } from "./river"
import { terminal } from "./yard"

test("check in at the gate and hold departure for an independent scale review", async ({
  page: p,
  add,
  browser,
}) => {
  const gate = await colleague(browser, add, "gate")
  try {
    const { yard, details, visit } = await terminal(add)
    const username = (await (await gate.request.get("/api/session/")).json()).user.username
    await p.goto(yard.link)
    await open(p, "分派门岗", evidence)
    await lookup(p, "clerk", username)
    await save(p)
    const r = await visit({ weighing: "pair" })
    await gate.setViewportSize({ width: 390, height: 844 })
    await gate.goto(r.link)
    await expect(button(gate, "比较改约")).toHaveCount(0)
    const execute = async (person: Page, name: string, minute: number, more: Record<string, string>) => {
      await open(person, name, {
        at: hour(-6 + minute / 60),
        reference: "STEP" + minute,
        ...evidence,
        ...more,
      })
      await dialog(person).getByLabel("实际时间 · 时区").selectOption("+00:00")
      if (name === "复核磅差") await field(dialog(person), "decision").selectOption("accept")
      await save(person)
    }
    const move = (position: string, m: number) => execute(gate, "开始下一步", m, { position })
    const finish = (position: string, m: number) => execute(gate, "结束本次占用", m, { position })
    await execute(gate, "核验报到", 0, {
      appointment: details.reference,
      driver: details.driver,
      plate: details.plate,
    })
    await move("GT", 1)
    await finish("GT", 6)
    await move("W1", 10)
    await execute(gate, "登记磅单", 12, { gross: "10400" })
    await finish("W1", 15)
    await move("D1", 20)
    await finish("D1", 51)
    await move("W1", 55)
    await execute(gate, "登记磅单", 56, { gross: "6220" })
    await expect(gate.getByRole("table", { name: /现场磅单/ })).toContainText("-20")
    await expect(button(gate, "结束本次占用")).toHaveCount(0)
    await expect(button(gate, "复核磅差")).toHaveCount(0)
    await fit(gate)
    await p.goto(r.link)
    await execute(p, "复核磅差", 57, { ticket: "STEP56" })
    await gate.reload()
    await finish("W1", 60)
    await move("GT", 65)
    await finish("GT", 70)
    await expect(gate.locator("h1 .badge")).toHaveText("已离场")
    await expect(gate.getByRole("table", { name: "现场占用" }).locator("tbody tr")).toHaveCount(5)
    await fit(gate)
  } finally {
    await gate.close()
  }
})
