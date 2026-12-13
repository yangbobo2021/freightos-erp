// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, colleague, field, fit, save, dialog, open } from "./support"
import { tripFixture } from "./trips"
import { fileEvidence, inMinutes } from "./road"

test("dispatch to one driver and reconcile station receipts and actual mileage on mobile", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  const mobile = await colleague(browser, add, "driver")
  try {
    const { id, item, plan, run, url, duty, respond, info } = await tripFixture(p, add, manager, mobile)
    await mobile.setViewportSize({ width: 380, height: 845 })
    const act = async (name: string, minutes: number, values: Record<string, string> = {}) => {
      await open(mobile, name, { at: inMinutes(minutes).slice(0, 16), ...fileEvidence, ...values })
      await dialog(mobile).getByLabel("实际时间 · 时区").selectOption("+00:00")
    }
    const badge = mobile.locator("h1 .badge")
    await mobile.goto("/work/road-runs")
    await mobile.locator('a[href="' + url + '"]').click()
    await expect(badge).toHaveText("待司机接单")
    await expect(mobile.locator("body")).not.toContainText("GBP")
    await act("接受或退回运次", -155)
    await field(dialog(mobile), "decision").selectOption("accept")
    await save(mobile)
    await expect(badge).toHaveText("已接单")
    await respond(
      duty.link.slice(1) + "/begin",
      {
        at: inMinutes(-150),
        power: "RG" + id,
        km: 50000,
        check_0_0: true,
        check_0_1: true,
        ...fileEvidence,
      },
      (await info(duty.link)).version,
    )
    const station = async (
      name: string,
      n: number,
      site: string,
      values: Record<string, string> = {},
    ) => {
      await act(name, n, { site: site + id, ...values })
      await save(mobile)
    }
    await station("运次出发", -106, "A", { plate: "RG" + id, km: "50000" })
    await expect(badge).toHaveText("运输中")
    await station("登记到场", -105, "A", { km: "50000" })
    await station("开始交接", -100, "A")
    await station("确认交接批次", -94, "A", {
      order: item.number,
      pieces: "4",
      reference: "FROM",
      witness: "Ian Lee",
    })
    await station("确认离场", -91, "A")
    await station("登记到场", -70, "B", { km: "50012" })
    await station("开始交接", -51, "B")
    await station("确认交接批次", -48, "B", {
      order: item.number,
      pieces: "3",
      reference: "TO-1",
      witness: "Vicky",
    })
    await expect(mobile.locator("body")).toContainText("3 / 4")
    await act("确认交接批次", -44, {
      site: "B" + id,
      order: item.number,
      pieces: "1",
      reference: "TO-2",
      witness: "Vicky",
    })
    const form = dialog(mobile)
    const pad = form.getByLabel("手写签名")
    await pad.scrollIntoViewIfNeeded()
    const box = (await pad.boundingBox())!
    await mobile.mouse.move(box.x + 20, box.y + 40)
    await mobile.mouse.down()
    for (const [x, y] of [
      [40, 20],
      [60, 60],
      [80, 20],
      [110, 50],
    ])
      await mobile.mouse.move(box.x + x, box.y + y, { steps: 5 })
    await mobile.mouse.up()
    await expect(form).toContainText("已签写")
    const stub = await pad.screenshot()
    await field(form, "photo").setInputFiles({ name: "stub.png", mimeType: "image/png", buffer: stub })
    await expect(form.getByAltText("现场影像")).toBeVisible()
    await field(form, "authorised").check()
    await save(mobile)
    await station("确认离场", -43, "B")
    await station("登记到场", -19, "A", { km: "50027" })
    await expect(badge).toHaveText("已完成")
    await fit(mobile)
    await p.goto(url)
    await expect(p.locator("h1")).toContainText(run.heading)
    await expect(p.getByRole("table", { name: "运次实绩" })).toContainText("TO-2")
    await expect(p.locator(".work-stats")).toContainText("27")
    await p.goto(item.link)
    await p
      .getByRole("table", { name: "交接回执" })
      .getByRole("row")
      .filter({ hasText: "TO-2" })
      .getByRole("link")
      .first()
      .click()
    await expect(p.locator(".work-proof img").first()).toBeVisible()
    await p.getByRole("button", { name: "单据与打印" }).click()
    await expect(p.getByRole("heading", { name: "交货签收证明" })).toBeVisible()
    await expect(p.locator(".work-print .work-proof img")).toHaveCount(2)
    await fit(p)
    await p.goto(plan.link)
    await expect(p.locator("h1 .badge")).toHaveText("已完成")
  } finally {
    await mobile.close()
    await manager.close()
  }
})
