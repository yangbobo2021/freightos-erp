// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { readFile } from "node:fs/promises"
import { createHash } from "node:crypto"
import { day } from "../src/labels"
import { direct } from "./air-direct"
import {
  button,
  colleague,
  currentRecord,
  dialog,
  field,
  fill,
  fit,
  lookup,
  open,
  peerAccess,
  save,
  test,
  unique,
} from "./support"

async function now(p: Page, input: string) {
  await dialog(p).locator(".work-time select").selectOption("+00:00")
  await field(dialog(p), input).fill(new Date().toISOString().slice(0, 23))
}

test("authorize a specific direct waybill disclosure and withdraw its source after receipt", async ({
  page: p,
  browser,
  add,
}) => {
  const { file, job, customer } = await direct(add, "751", 2)
  const credential = await add("work/air-credentials/0/new", {
    customer: customer.id,
    shipper: "Moda & Co.",
    origin: "PVG",
    issuer: "Partner",
    reference: "REF-" + unique(),
    valid_from: day(-10),
    valid_until: day(20),
  })
  const mgr = await colleague(browser, add, "manager")
  const peer = await peerAccess(mgr)
  await peer(
    credential.link.slice(1) + "/verify",
    { evidence: "Confirmed with the partner" },
    credential.version,
  )
  const house = (await currentRecord(p, file.link)).content.extra.houses[0].id
  await add(
    file.link.slice(1) + "/review",
    { credential: credential.id, house: String(house), evidence: "Reviewed air file" },
    file.version,
  )
  const original = await add("documents", {
    shipment: job.id,
    kind: "other",
    text: "Existing original declaration",
    filename: "statement-" + unique() + ".txt",
  })
  await add(
    "documents/" + original.id + "/review",
    { fields: {}, note: "Original checked" },
    original.version,
  )
  await p.goto(file.link)
  await open(p, "核对声明交接", { recipient: "Maple", channel: "Authorized portal", deadline: day(2) })
  await lookup(p, "original", original.number)
  await field(dialog(p), "gate").selectOption("receive")
  await button(dialog(p), "查看方案").click()
  await expect(dialog(p)).toContainText("751-12345675")
  await expect(dialog(p)).toContainText(original.number)
  await button(dialog(p), "核对方案").click()
  const base = "https://partner.example.org/air/"
  await fill(dialog(p), {
    declaration_id: base + "statement",
    issuer_id: base + "entity",
    waybill_id: base + "wb",
    shipment_id: base + "job",
    issued_on: day(-1) + "T10:00",
    authority: "Original and addressee verified",
  })
  await field(dialog(p), "status").selectOption("NSC")
  await save(p)
  await expect(p).toHaveURL(/\/work\/air-declarations\/\d+$/)
  await expect(p.locator("h1 .badge")).toHaveText("待复核")
  const label = "交接文件 · ONE Record"
  await expect(button(p, label)).toHaveCount(0)
  await mgr.goto(p.url())
  await open(mgr, "复核交接", { evidence: "Permission and partner checked" })
  await field(dialog(mgr), "decision").selectOption("approved")
  await save(mgr)
  await expect(mgr.locator("h1 .badge")).toHaveText("待传递")
  const download = mgr.waitForEvent("download")
  await button(mgr, label).click()
  const attachment = await download
  expect(attachment.suggestedFilename()).toMatch(/-v1\.jsonld$/)
  const bytes = await readFile(await attachment.path())
  const record = await currentRecord(mgr, new URL(mgr.url()).pathname)
  const checksum = createHash("sha256").update(bytes).digest("hex")
  expect(checksum).toBe(record.content.extra.checksum)
  expect(bytes.toString()).toContain("12345675")
  expect(bytes.toString()).not.toMatch(/Maple|Moda|Original and addressee|Authorized portal/)
  await open(mgr, "登记实际交接", { reference: "C-10", checksum, evidence: "Partner receipt" })
  await now(mgr, "sent")
  await save(mgr)
  await expect(mgr.locator("h1 .badge")).toHaveText("待回执")
  await mgr.setViewportSize({ width: 375, height: 812 })
  await open(mgr, "登记接收回执", {
    transmission: "C-10",
    reference: "A-21",
    evidence: "Partner portal",
  })
  await field(dialog(mgr), "decision").selectOption("accepted")
  await now(mgr, "at")
  await save(mgr)
  await expect(mgr.locator("h1 .badge")).toHaveText("已收妥")
  await fit(mgr)
  await peer(
    credential.link.slice(1) + "/withdraw",
    { evidence: "Issuer revoked" },
    (await currentRecord(mgr, credential.link)).version,
  )
  await mgr.reload()
  await expect(mgr.locator("h1 .badge")).toHaveText("资料失效")
  await expect(button(mgr, label)).toHaveCount(0)
  await expect(mgr.getByText("A-21", { exact: true })).toBeVisible()
  await fit(mgr)
  await mgr.close()
})
