// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, lookup, field, dialog, save, fit, colleague, currentRecord } from "./support"
import { points, fileEvidence } from "./road"

test("limit gate access to the assigned yard and withdraw it on the same shift", async ({
  page: p,
  browser,
  add,
}) => {
  const gate = await colleague(browser, add, "gate")
  try {
    const { id, first, last } = await points(add)
    const username = (await (await gate.request.get("/api/session/")).json()).user.username
    const prep = (site: number, k: string) =>
      add("work/yards/0/new", { site, code: k + id, kind: "multi", ...fileEvidence })
    const yard = await prep(first.id, "WEST")
    await prep(last.id, "EAST")
    await p.goto("/work/yard-points")
    await open(p, "新增作业位", { code: "IN-" + id, area: "North", gross: "46000", ...fileEvidence })
    await lookup(p, "yard", "WEST" + id)
    await field(dialog(p), "kind").selectOption("gate")
    await field(dialog(p), "direction").selectOption("in")
    await save(p, "保存")
    await expect(p.locator("h1")).toContainText("IN-" + id)
    await p.goto(yard.link)
    await open(p, "分派门岗", fileEvidence)
    await lookup(p, "clerk", username)
    await save(p)
    await expect(p.getByRole("table", { name: "门岗分派" })).toContainText(username)
    await gate.setViewportSize({ width: 390, height: 844 })
    const requests = new Set<string>()
    gate.on("request", (req) => requests.add(new URL(req.url()).pathname))
    await gate.goto("/work/yards")
    await expect(gate.locator(".station-view")).toBeVisible()
    await expect(gate.locator("body")).toContainText("WEST" + id)
    await expect(gate.locator("body")).not.toContainText("EAST" + id)
    await gate
      .locator('a[href="' + yard.link + '"]')
      .first()
      .click()
    await expect(gate.getByRole("table", { name: "设施和作业位置" })).toContainText("IN-" + id)
    await expect(gate.locator("body")).not.toContainText("门岗分派")
    await fit(gate)
    expect(
      [...requests].filter(
        (x) => x.startsWith("/api/") && !x.startsWith("/api/work/") && x !== "/api/session/",
      ),
    ).toEqual([])
    await open(p, "撤回门岗分派", fileEvidence)
    await lookup(p, "grant", username)
    await save(p)
    const detail = await currentRecord(p, yard.link)
    expect(detail.version).toBeGreaterThan(yard.version)
    await gate.goto("/work/yards")
    await expect(gate.locator("h1")).toContainText("场站资源")
    await expect(gate.locator("body")).not.toContainText("WEST" + id)
  } finally {
    await gate.close()
  }
})
