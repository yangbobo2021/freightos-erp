// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { type Add, field, open, save, lookup, dialog } from "./support"
import { day } from "../src/labels"

export async function certificateSource(add: Add, job: number, text: string, kind = "other") {
  const doc = await add("documents", { shipment: job, kind, text })
  await add("documents/" + doc.id + "/review", { fields: {}, note: "Confirmed source" }, doc.version)
  return doc.number
}

export const status = (p: Page, value: string) => expect(p.locator("h1 .badge")).toHaveText(value)
export const hour = (n: number) => day(-1) + "T" + ("0" + n).slice(-2) + ":00"

export async function approve(p: Page, peer: Page) {
  await status(p, "待复核")
  await peer.goto(p.url())
  await open(peer, "独立复核", { evidence: "Originals, scope and mandate checked" })
  await field(dialog(peer), "decision").selectOption("accept")
  await save(peer)
  await status(peer, "待送审")
}

export async function fileApplication(p: Page, code: string, at: number) {
  await p.reload()
  await open(p, "登记实际申请", {
    at: hour(at),
    reference: code,
    evidence: "Receipt of application " + code,
  })
  await save(p)
  await status(p, "待答复")
}

export async function recordIssue(p: Page, peer: Page, doc: string, reference: string) {
  await open(p, "登记答复与签发", {
    at: hour(16),
    reference,
    signatory: "Test issuer",
    issued: day(-1),
    effective: day(-1),
    expires: day(20),
    evidence: "Record of external issue " + reference,
  })
  await field(dialog(p), "decision").selectOption("issue")
  await lookup(p, "document", doc)
  await save(p)
  await status(p, "待验真")
  await peer.goto(p.url())
  await open(peer, "登记证书验真", { evidence: "Issuer confirmation " + reference })
  await save(peer)
  await status(peer, "已验真")
  await expect(peer.locator("main")).toContainText(reference)
}
