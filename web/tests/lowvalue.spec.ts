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
  link,
} from "./support"

test("split an ecommerce file and route an exception from a parcel", async ({
  page: p,
  browser,
  add,
}) => {
  const k = unique()
  const customer = await add("customers", { name: "Postal " + k })
  const j = await add("shipments", {
    customer: customer.id,
    mode: "parcel",
    direction: "import",
    origin: "CNSHA",
    destination: "AUSYD",
    equipment: "PIECE",
    quantity: 2,
    goods: "Paper goods",
    shipper: "Seller",
    consignee: "Express agent",
    packages: 2,
    weight: 3,
    volume: 1,
  })
  const peer = await colleague(browser, add, "manager")
  try {
    const review = await peerAccess(peer)
    const program = await add("work/parcel-programs/0/new", {
      code: k,
      edition: "1",
      scheme: "local",
      jurisdiction: "AU",
      mode: "parcel",
      channel: "Reviewed test route",
      authorization: "Agent permit",
      source: "Manual",
      valid_from: day(-1),
      valid_until: day(5),
      currency: "AUD",
      aggregate: "order",
      limit: 100,
      evidence: "Verified mandate",
    })
    await review(
      program.link.slice(1) + "/review",
      { decision: "accept", evidence: "Region checked" },
      program.version,
    )
    await p.goto("/work/parcel-clearance")
    await open(p, "导入并分流", { applicable_on: day(0) })
    await lookup(p, "shipment", j.number)
    await lookup(p, "program", k)
    const source = [
      "tracking,order,seller,buyer,recipient,address,tax_ref,item,description,origin,hs,units,gross,value,currency,control",
      "P" + k + ",A1,A,B,Ben,Sydney,T1,I1,Books,CN,490199,3,1,50,AUD,standard",
      "Q" + k + ",A2,A,C,Clara,Melbourne,,I2,Books,CN,490199,6,2,70,AUD,standard",
    ].join("\n")
    await field(dialog(p), "original").setInputFiles({
      name: "orders.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(source),
    })
    await expect(field(dialog(p), "original-text")).toHaveValue(source)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p)).toContainText("税务凭据缺失")
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), {
      reference: k,
      filer: "Broker",
      office: "SYD",
      cutoff: day(1) + "T09:00",
      evidence: "Carrier list",
    })
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待核对")
    const batch = p.url()
    await link(p, "Q" + k).click()
    await expect(p.getByText("Melbourne", { exact: true })).toBeVisible()
    await expect(button(p, "整组转常规")).toHaveCount(0)
    await peer.goto(batch)
    await open(peer, "复核批次", { evidence: "Bulk checked" })
    await field(dialog(peer), "decision").selectOption("accept")
    await save(peer)
    await expect(peer.locator("h1 .badge")).toHaveText("已复核")
    await fit(peer)
    await p.goto(batch)
    await open(p, "登记递交或回执", {
      at: day(-1) + "T13:00",
      identifier: k,
      reference: "Ref",
      evidence: "Broker",
      note: "Filed with agent",
    })
    await field(dialog(p), "scope").selectOption("bulk")
    await field(dialog(p), "action").selectOption("sent")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("办理中")
  } finally {
    await peer.close()
  }
})
