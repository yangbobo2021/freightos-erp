// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  open,
  dialog,
  save,
  colleague,
  field,
  peerAccess,
  fit,
  lookup,
  fill,
  button,
} from "./support"
import { canal, hour, evidence } from "./river"

test("optimise a rotation and retain the other berth until recall is acknowledged", async ({
  page: p,
  add,
  browser,
}) => {
  const peer = await colleague(browser, add, "manager")
  try {
    const { id, a, b } = await canal(add, await peerAccess(peer))
    await p.goto("/work/river-voyages")
    await open(p, "优化挂靠", {
      voyage: "ROT" + id,
      earliest: hour(12),
      latest: hour(32),
      "stops-0-moves": "10",
      "stops-1-sail": "180",
      "stops-1-moves": "10",
    })
    await lookup(p, "formation", "Group " + id)
    await lookup(p, "stops-0-terminal", a.code)
    await lookup(p, "stops-1-terminal", b.code)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p).getByRole("table", { name: "当地排程" })).toContainText("DOCK-RTM" + id)
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), evidence)
    await save(p, "保存")
    const state = p.locator("h1 .badge")
    await expect(state).toHaveText("内部预留")
    const receipt = async (action: string, h: number, other: Record<string, string> = {}) => {
      await open(p, action, { reference: "T" + id + h, at: hour(h), ...evidence, ...other })
      await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
      if (action === "登记码头回复") await field(dialog(p), "response").selectOption("reject")
      await save(p)
    }
    await receipt("登记预约已送", -8)
    await p.setViewportSize({ width: 390, height: 844 })
    await receipt("登记码头回复", -7, { seq: "2" })
    await expect(state).toHaveText("待撤约")
    await receipt("逐站撤销回执", -6, { seq: "1" })
    await expect(state).toHaveText("已释放")
    await fit(p)
    await open(p, "重排挂靠")
    await expect(field(dialog(p), "voyage")).toHaveValue("ROT" + id)
    await button(dialog(p), "查看方案").click()
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), evidence)
    await save(p)
    await expect(p.getByRole("table", { name: "历史挂靠" })).toContainText("拒绝")
    await expect(state).toHaveText("内部预留")
    await fit(p)
  } finally {
    await peer.close()
  }
})
