// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  button,
  colleague,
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

test("reconcile an air filing with an independent reviewer", async ({ page: p, browser, add }) => {
  const key = unique()
  const c = await add("customers", { name: "Origin " + key })
  const route = { mode: "air", direction: "import", origin: "CNPVG", destination: "JPNRT" }
  const reference = "R-" + key
  const sequence = parseInt(key.slice(0, 5), 16)
  const mbl = "812-" + String(sequence).padStart(7, "0") + String(sequence % 7)
  const consol = await add("consols", {
    ...route,
    mbl,
    voyage: "L213",
    carrier: "Air",
    vessel: "A330",
    etd: day(1),
    eta: day(2),
  })
  await add("shipments", {
    ...route,
    reference,
    consol: consol.id,
    customer: c.id,
    shipper: "Sail",
    consignee: "Leaf",
    goods: "Books",
    weight: "120",
    volume: "2",
    packages: 12,
    equipment: "LOOSE",
    quantity: 1,
    hbl: "H-" + key,
  })
  const peer = await colleague(browser, add, "manager")
  try {
    const accept = await peerAccess(peer)
    const policy = await add("work/advance-policies/0/new", {
      jurisdiction: "JP",
      flow: "import",
      mode: "air",
      code: key,
      edition: "1",
      scheme: "local",
      authority: "Office",
      source: "Reviewed mandate",
      stage: "arrive",
      lead: 90,
      zone: "Asia/Tokyo",
      reporting: "multiple",
      valid_from: day(-1),
      valid_until: day(12),
      evidence: "Route",
    })
    await accept(
      policy.link.slice(1) + "/review",
      { decision: "accept", evidence: "Checked route" },
      policy.version,
    )
    await p.goto("/work/advance-reports")
    await open(p, "检索预报要求", { scheduled: day(2) + "T09:00" })
    await lookup(p, "consol", consol.number)
    await button(dialog(p), "查看方案").click()
    await button(dialog(p), "核对方案").click()
    await expect(field(dialog(p), "gross")).toHaveValue("120")
    await fill(dialog(p), {
      reference,
      filer: "Reporting party",
      identifier: "Agent 1",
      office: "NRT",
      evidence: "Schedule",
    })
    await save(p, "保存")
    await open(p, "匹配分票")
    const csv =
      "master,bill,reference,packages,gross,shipper,consignee\n" +
      [mbl, "H-" + key, reference, 13, 120, "Sail", "Leaf"].join(",")
    await field(dialog(p), "partner").setInputFiles({
      name: "bills.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(csv),
    })
    await expect(field(dialog(p), "partner-text")).toHaveValue(csv)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("件数差异")
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), {
      "rows-0-link_key": "P-22",
      "rows-0-shipper_address": "Origin address",
      "rows-0-consignee_address": "Japan address",
      correction: "Partner confirmed 12, PDF receipt 321",
    })
    await save(p)
    await open(p, "送审舱单", { evidence: "Signed list" })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待独立复核")
    await peer.goto(p.url())
    await open(peer, "复核舱单", { evidence: "Approved" })
    await field(dialog(peer), "decision").selectOption("accept")
    await save(peer)
    await expect(peer.locator("h1 .badge")).toHaveText("待报送")
    await expect(peer.getByText(/分单 · H-.* · JSON/)).toBeVisible()
    await fit(peer)
  } finally {
    await peer.close()
  }
})
