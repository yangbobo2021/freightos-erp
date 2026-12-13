// SPDX-FileCopyrightText: 2026 yangbobo2021
import { readFileSync } from "node:fs"
import { expect } from "@playwright/test"
import {
  test,
  colleague,
  button,
  dialog,
  save,
  open,
  fill,
  fit,
  peerAccess,
  currentRecord,
} from "./support"
import { connected } from "./office"
import { day } from "../src/labels"

test("Review an electronic pack, file the original, post its receipt and relay actual local progress", async ({
  page,
  add,
  browser,
}) => {
  const { a, b, client, buyer, source } = await connected(page, add)
  const lane = { mode: "ocean", origin: "CNSHA", destination: "USLAX" }
  const data = {
    ...lane,
    hbl: "F-118",
    goods: "Fans",
    shipper: "Works",
    consignee: "Import Co",
    quantity: 1,
    equipment: "LCL",
    packages: 5,
    weight: 250,
    volume: 5,
  }
  const job = await a("shipments", { ...data, customer: client.id })
  const consol = await b("consols", {
    ...lane,
    direction: "import",
    carrier: "Ocean One",
    mbl: "M118",
    vessel: "Wave",
    voyage: "V4",
    etd: day(5),
    eta: day(35),
  })
  const local = await b("shipments", {
    ...data,
    customer: buyer.id,
    direction: "import",
    booking: "BK-1",
    consol: consol.id,
  })
  const p = await colleague(browser, a, "ops"),
    reviewer = await colleague(browser, a, "manager"),
    r = await colleague(browser, b, "ops")
  try {
    const approve = await peerAccess(reviewer, source.id)
    const text = "Approved original for partner"
    const doc = await a("documents", {
      shipment: job.id,
      kind: "packing",
      text,
      filename: "internal-list.txt",
    })
    await a("documents/" + doc.id + "/review", { fields: {}, note: "Verified" }, doc.version)
    const pack = await a("work/dossiers/0/new", {
      shipment: job.id,
      recipient: "西岸代理",
      medium: "electronic",
      purpose: "trade",
      instruction: "Scope and authority",
      due: day(1),
    })
    const label = pack.link.slice(1)
    const item = await a(
      label + "/list",
      { items: [{ name: "Internal label", kind: "packing", document: doc.id }], evidence: "Selected" },
      pack.version,
    )
    const submitted = await a(label + "/submit", { evidence: "Submitted" }, item.version)
    await approve(
      label + "/review",
      { decision: "accept", evidence: "Reviewed pack" },
      submitted.version,
    )
    await p.goto("/handover")
    await open(p, "准备交接")
    await button(dialog(p), "单票").last().click()
    await dialog(p).locator(".picker button").filter({ hasText: job.number }).click()
    for (const value of ["parties", "progress"])
      await dialog(p)
        .locator('input[value="' + value + '"]')
        .check()
    await dialog(p).locator('[name="packs"]').check()
    await button(dialog(p), "生成草稿").click()
    await p.waitForURL(/handover\/out\/\d+$/)
    await reviewer.goto("/decisions?scope=review&q=" + job.number)
    await expect(reviewer.locator(".agenda-detail")).toContainText("交接待核准")
    await reviewer.locator(".agenda-detail .primary").click()
    const original = reviewer.waitForEvent("download")
    await button(reviewer, "下载原件").click()
    expect(readFileSync(await (await original).path(), "utf8")).toBe(text)
    await open(reviewer, "核准并发布", { evidence: "Content verified" })
    for (const option of await dialog(reviewer).getByRole("checkbox").all()) await option.check()
    await save(reviewer, "核准并发布")
    await r.goto("/decisions?q=" + job.number)
    await expect(r.locator(".agenda-detail")).toContainText("待接收交接")
    await r.locator(".agenda-detail .primary").click()
    await expect(r.locator("main")).not.toContainText("internal-list")
    await open(r, "核对接收")
    await dialog(r).locator(".xl-matches button").filter({ hasText: local.number }).click()
    await button(dialog(r), "预览接收").click()
    await fill(dialog(r), { evidence: "Mapped locally" })
    await save(r, "确认接收")
    await r.goto("/shipments/" + local.id)
    await r.locator(".affiliated").getByRole("link", { name: "收件交接" }).click()
    await expect(r.getByRole("button", { name: "仅看关联单票 · 清除" })).toBeVisible()
    await r.getByRole("link", { name: "查看交接" }).click()
    await open(r, "接收入档", { evidence: "Local file inspection" })
    await save(r, "接收入档")
    await expect(r.getByRole("link", { name: "本地文件" })).toBeVisible()
    await b(
      "shipments/" + local.id + "/advance",
      { stage: "booked", occurred_on: day(-2), evidence: "Private receiver details" },
      local.version,
    )
    await r.reload()
    await r.getByLabel("待回传节点").selectOption({ index: 1 })
    await open(r, "回传节点", { evidence: "Permitted" })
    await save(r, "回传节点")
    await reviewer.goto("/shipments/" + job.id)
    await reviewer.locator('.affiliated a[href^="/handover/out/"]').click()
    await open(reviewer, "登记逐件回执", { evidence: "Receipt checked" })
    await save(reviewer, "登记逐件回执")
    await expect(reviewer.locator("main")).toContainText("回执已登记")
    await expect(reviewer.locator("main")).not.toContainText("Private receiver details")
    await open(reviewer, "核对回传", { evidence: "Confirmed in origin office" })
    await save(reviewer, "核对回传")
    await expect(button(reviewer, "核对回传")).toHaveCount(0)
    expect((await currentRecord(page, "/shipments/" + job.id, source.id)).stage).toBe("draft")
    await reviewer.setViewportSize({ width: 390, height: 844 })
    await fit(reviewer)
  } finally {
    await p.close()
    await reviewer.close()
    await r.close()
  }
})
