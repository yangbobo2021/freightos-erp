// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, dialog, save, colleague, peerAccess, fit, lookup } from "./support"
import { activeRail, verification, afterHours } from "./rail"

test("marshal and unload a rail consignment, preserving wagon custody through arrival", async ({
  page: p,
  browser,
  add,
}) => {
  const lead = await colleague(browser, add, "manager")
  try {
    const { train, order, setup } = await activeRail(p, add, await peerAccess(lead))
    await p.goto(train.link)
    const act = async (name: string, n: number, extra: Record<string, string> = {}) => {
      await open(p, name, {
        at: afterHours(n).slice(0, 16),
        reference: "E" + setup.id + n,
        counterparty: "Duty carrier",
        ...verification,
        ...extra,
      })
      await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
      if (extra.packages) await lookup(p, "hop", order.number)
      await save(p)
    }
    const wagon = { wagons: "1" },
      lot = { packages: "30", weight: "20000" }
    await act("始发报到", -82)
    await act("登记编入", -81.8, wagon)
    await act("登记接装", -81.5, lot)
    await act("登记发车", -81, wagon)
    await expect(p.locator("h1 .badge")).toHaveText("在途")
    await p.setViewportSize({ width: 390, height: 850 })
    await act("登记抵站", -77, wagon)
    await expect(p.getByRole("table", { name: "本站点交" })).toContainText(order.number)
    await act("核对卸交", -76.8, lot)
    await act("登记摘下", -76.6, wagon)
    await act("终到交清", -76)
    await expect(p.locator("h1 .badge")).toHaveText("终到")
    await expect(p.getByRole("table", { name: "运行与交接回执" })).toContainText(
      "E" + setup.id + "-76.6",
    )
    await fit(p)
    await p.goto(order.link)
    await expect(p.locator("h1 .badge")).toHaveText("已到站")
  } finally {
    await lead.close()
  }
})
