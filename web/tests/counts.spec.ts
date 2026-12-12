// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  open,
  fill,
  lookup,
  button,
  field,
  dialog,
  save,
  fit,
  colleague,
  peerAccess,
} from "./support"
import { setupSite } from "./warehouse"

test("assign a blind counter and approve only after the physical submission", async ({
  page: p,
  add,
  browser,
}) => {
  const { contract, id, product, pick } = await setupSite(add)
  const initial = await add("work/stock-opening/0/new", {
    contract: contract.id,
    reference: id,
    at: day(-1) + "T09:30:00+08:00",
    items: [{ product: product.id, bin: pick.id, quantity: 6, batch: id }],
    evidence: "Opening",
  })
  const supervisor = await colleague(browser, add, "manager")
  const counter = await colleague(browser, add, "counter")
  try {
    const approve = await peerAccess(supervisor)
    await approve(
      initial.link.slice(1) + "/review",
      { decision: "accept", evidence: "Verified" },
      initial.version,
    )
    const operator = (await (await counter.request.get("/api/session/")).json()).user.username
    await p.goto("/work/stock-counts")
    await open(p, "推荐盘点范围")
    await lookup(p, "contract", id)
    await button(dialog(p), "查看方案").click()
    await button(dialog(p), "核对方案").click()
    await lookup(p, "worker", operator)
    await fill(dialog(p), { due: day(1), evidence: "Physical inspection" })
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待清点")
    const path = new URL(p.url()).pathname
    await counter.setViewportSize({ width: 390, height: 844 })
    const requests = new Set<string>()
    counter.on("request", (r) => requests.add(new URL(r.url()).pathname))
    await counter.goto("/")
    await expect(counter.locator(".station-view")).toBeVisible()
    await counter.locator('a[href="' + path + '"]').click()
    await expect(counter.locator("h1 .badge")).toHaveText("待清点")
    await expect(counter.locator("body")).not.toContainText("账面")
    await fit(counter)
    await open(counter, "提交实盘")
    await expect(field(dialog(counter), "items-0-quantity")).toHaveValue("")
    await fill(dialog(counter), {
      "items-0-bin": "P" + id,
      "items-0-scan": id,
      "items-0-quantity": "6",
      evidence: "Manual tally",
    })
    await save(counter)
    await expect(counter.locator("h1 .badge")).toHaveText("待核准")
    expect(
      [...requests].filter(
        (x) => x.startsWith("/api/") && !x.startsWith("/api/work/") && x !== "/api/session/",
      ),
    ).toEqual([])
    await p.reload()
    await open(p, "盘点核准", { evidence: "Observed and matched" })
    await field(dialog(p), "decision").selectOption("approve")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已核准")
  } finally {
    await supervisor.close()
    await counter.close()
  }
})
