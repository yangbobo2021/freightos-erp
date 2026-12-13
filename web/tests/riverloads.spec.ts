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
  currentRecord,
} from "./support"
import { canal, connection, riverFreight, activeOrder, containerId, evidence } from "./river"

test("allocate a sealed import container and recover capacity without releasing its seal", async ({
  page: p,
  add,
  browser,
}) => {
  const peer = await colleague(browser, add, "manager")
  try {
    const s = await canal(add, await peerAccess(peer))
    const run = await connection(p, add, s)
    const { r } = await riverFreight(add, s)
    await p.goto(r.link)
    await open(p, "按余量分批", { mark: "LOT" + s.id })
    await button(dialog(p), "查看方案").click()
    await button(dialog(p), "核对方案").click()
    await expect(field(dialog(p), "items-0-packages")).toHaveValue("10")
    await lookup(p, "box", containerId(s.id))
    await lookup(p, "owner", "Inland " + s.id)
    await fill(dialog(p), { tare: "2200", gross_limit: "30000", ...evidence })
    await save(p)
    await expect(p.getByRole("table", { name: "货批与设备" })).toContainText("14200")
    await activeOrder(add, { ...r, version: (await currentRecord(p, r.link)).version }, s.id)
    await p.reload()
    await open(p, "比较配载")
    await field(dialog(p), "policy").selectOption("reliable")
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p).getByRole("table", { name: "建议配载" })).toContainText("V" + s.id)
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), evidence)
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已配载")
    await p.goto(run.link)
    await expect(p.getByRole("table", { name: "合同与逐船余量" })).toContainText("885800")
    await p.setViewportSize({ width: 390, height: 844 })
    await fit(p)
    await p.goto(r.link)
    await open(p, "撤回配载", evidence)
    await save(p)
    await expect(p.getByRole("table", { name: "方案沿革" })).toContainText("撤回")
    await expect(p.getByRole("table", { name: "货批与设备" })).toContainText("SEAL-" + s.id)
    await fit(p)
  } finally {
    await peer.close()
  }
})
