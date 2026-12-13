// SPDX-FileCopyrightText: 2026 yangbobo2021
import { readFileSync } from "node:fs"
import { expect } from "@playwright/test"
import {
  test,
  peerAccess,
  colleague,
  button,
  link,
  open,
  lookup,
  fit,
  save,
  currentRecord,
} from "./support"
import { house, portal } from "./client"
import { day } from "../src/labels"

test("publish reviewed client files and confirm receipt separately from the notice", async ({
  page: p,
  browser,
  add,
}) => {
  const { customer, job, identity } = await house(add)
  const peer = await colleague(browser, add, "manager")
  const guest = await portal(browser, add, customer.id, ["track", "documents"])
  try {
    const approve = await peerAccess(peer)
    const text = "Client original " + identity
    const doc = await add("documents", { shipment: job.id, kind: "invoice", text })
    await add("documents/" + doc.id + "/review", { fields: {}, note: "Verified" }, doc.version)
    const pack = await add("work/dossiers/0/new", {
      shipment: job.id,
      recipient: "Sea State " + identity,
      medium: "electronic",
      purpose: "trade",
      instruction: "Only designated contact",
      due: day(1),
    })
    const label = pack.link.slice(1)
    const item = await add(
      label + "/list",
      {
        items: [{ name: "Private staff label", kind: "invoice", document: doc.id }],
        evidence: "Agreed",
      },
      pack.version,
    )
    const check = await add(label + "/submit", { evidence: "Checked original" }, item.version)
    await approve(label + "/review", { decision: "accept", evidence: "Reviewed packet" }, check.version)
    const path = "work/dispatch-notices/0/"
    const plan = (await add(path + "prepare", {
      shipment: job.id,
      topic: "documents",
      pack: pack.id,
    })) as unknown as { preview: { options: { values: object }[] } }
    const n = await add(path + "new", {
      ...plan.preview.options[0].values,
      due: day(1),
      authority: "Customer approved portal",
      reply: true,
    })
    await approve(
      n.link.slice(1) + "/review",
      { decision: "approve", evidence: "Reviewed outbound edition" },
      n.version,
    )
    await p.goto(n.link)
    await open(p, "发布到客户门户", { evidence: "Confirmed recipient authorization" })
    await lookup(p, "contact", "Vida")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("等待回执")
    await guest.setViewportSize({ width: 375, height: 745 })
    await link(guest, "通知与交单").click()
    await expect(guest.locator(".cm-entry")).toContainText(job.number)
    await fit(guest)
    await guest.locator(".cm-entry").click()
    await expect(guest.locator("main")).toContainText("invoice-01.txt")
    await expect(guest.locator("main")).not.toContainText("Private staff label")
    const download = guest.waitForEvent("download")
    await button(guest, "下载").click()
    const file = await download
    expect(file.suggestedFilename()).toBe("invoice-01.txt")
    expect(readFileSync(await file.path(), "utf8")).toBe(text)
    await open(guest, "确认收到通知", { note: "Received notice " + identity })
    await save(guest, "提交")
    await expect(guest.locator(".cm-result")).toHaveText("已收妥")
    expect((await currentRecord(p, pack.link)).content.extra.state).toBe("sent")
    await fit(guest)
    await open(guest, "文件收妥", { note: "Checked invoice " + identity })
    await save(guest, "提交")
    await expect(button(guest, "文件收妥")).toHaveCount(0)
    expect((await currentRecord(p, pack.link)).content.extra.state).toBe("complete")
    await p.reload()
    await expect(p.locator("h1 .badge")).toHaveText("已收妥")
    await expect(p.locator(".work-board")).toContainText("Received notice " + identity)
    await open(p, "停止门户展示", { evidence: "End of access" })
    await save(p)
    await guest.reload()
    await expect(guest.locator("main")).not.toContainText("invoice-01.txt")
    await link(guest, "通知与交单").click()
    await expect(guest.locator("main")).toContainText("没有匹配的通知")
  } finally {
    await guest.close()
    await peer.close()
  }
})
