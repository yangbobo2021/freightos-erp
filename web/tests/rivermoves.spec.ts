// SPDX-FileCopyrightText: 2026 yangbobo2021
import { readFileSync } from "node:fs"
import { expect } from "@playwright/test"
import {
  test,
  colleague,
  peerAccess,
  dialog,
  field,
  open,
  save,
  fit,
  lookup,
  currentRecord,
} from "./support"
import { loadedBarge, terminalEvents, evidence, containerId, hour } from "./river"
import { advanceFile } from "./rail"

test("load and discharge a barge with terminal receipts and sign off an import", async ({
  page: p,
  browser,
  add,
}) => {
  const peer = await colleague(browser, add, "manager")
  try {
    const { run, order, s, job } = await loadedBarge(p, add, await peerAccess(peer))
    await p.goto(run.link)
    const pending = p.waitForEvent("download")
    await p.getByText("箱务回件模板", { exact: true }).click()
    const source = terminalEvents(readFileSync(await (await pending).path(), "utf8"))
    const path = run.link.slice(1),
      version = (await currentRecord(p, run.link)).version
    const plan = (await add(path + "/events", { source }, version)) as unknown as {
      preview: { options: { values: object }[] }
    }
    await add(path + "/apply_events", { ...plan.preview.options[0].values, ...evidence }, version)
    await advanceFile(p, add, job, ["booked", "departed"])
    await p.reload()
    const act = async (
      label: string,
      h: number,
      step: number,
      isLot = false,
      observed: Record<string, string> = {},
    ) => {
      const extra: Record<string, string> = isLot
        ? {
            serial: "V" + s.id,
            box: containerId(s.id),
            seal: "SEAL-" + s.id,
            packages: "10",
            weight: "14300",
          }
        : { lead: "V" + s.id }
      await open(p, label, {
        seq: String(step),
        visit: "CALL" + step + s.id,
        at: hour(h),
        reference: "M" + step + h,
        counterparty: "Quay clerk",
        ...extra,
        ...observed,
        ...evidence,
      })
      await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
      if (isLot) await lookup(p, "load", "UNIT-" + s.id)
      await save(p)
    }
    await act("登记靠泊", -60, 1)
    await act("登记装船", -59.8, 1, true)
    await act("登记离泊", -59.2, 1)
    await p.setViewportSize({ width: 390, height: 850 })
    await act("登记靠泊", -56, 2)
    const measured = { packages: "9", weight: "13100", seal: "NEW-" + s.id }
    await act("登记卸船差异", -55.95, 2, true, { ...measured, damage: "Wet carton", custody: "Berth A" })
    await expect(p.locator("h1 .badge")).toHaveText("待交接复核")
    await fit(p)
    const claimUrl = p.url()
    await peer.goto(claimUrl)
    await open(peer, "复核处置", {
      at: hour(-55.9),
      claim: "CLM-" + s.id,
      authority: "Principal approved",
      ...evidence,
    })
    await field(dialog(peer), "decision").selectOption("accept")
    await dialog(peer).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await save(peer)
    await expect(peer.locator("h1 .badge")).toHaveText("按实测交接")
    await p.goto(run.link)
    await act("登记卸船", -55.8, 2, true, measured)
    await act("登记离泊", -55.2, 2)
    await expect(p.locator("h1 .badge")).toHaveText("已完成")
    await expect(p.getByRole("table", { name: "内河作业实绩" })).toContainText("UNIT-" + s.id)
    await fit(p)
    await advanceFile(p, add, job, ["arrived", "cleared"], -1)
    await p.goto(order.link)
    await open(p, "登记驳运签收", {
      at: hour(-4),
      counterparty: "Receiver",
      authority: "Delivery order",
      reference: "POD" + s.id,
      place: "Gate 4",
      "lines-0-packages": measured.packages,
      "lines-0-weight": measured.weight,
      "lines-0-seal": measured.seal,
      ...evidence,
    })
    await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await lookup(p, "lines-0-lot", "UNIT-" + s.id)
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已交清")
    await expect(p.getByRole("table", { name: "签收与接管" })).toContainText("POD" + s.id)
    await advanceFile(p, add, job, ["delivered"], 0)
    await p.goto(claimUrl)
    await open(p, "登记结案", { at: hour(-1), reference: "SET-" + s.id, ...evidence })
    await field(dialog(p), "outcome").selectOption("settled")
    await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已结案")
    await fit(p)
  } finally {
    await peer.close()
  }
})
