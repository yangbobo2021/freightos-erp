// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  colleague,
  field,
  dialog,
  peerAccess,
  unique,
  open,
  save,
  fit,
  link,
  currentRecord,
} from "./support"
import { day } from "../src/labels"

test("match one supplier note to two AP bills and approve the full set independently", async ({
  page: p,
  add,
  browser,
}) => {
  const ref = unique()
  const vendor = "Air cargo line " + ref
  const client = await add("customers", { name: "Cargo " + ref })
  const peer = await colleague(browser, add, "finance")
  const verify = await peerAccess(peer)
  try {
    const bills: { id: number; reference: string; job: string }[] = []
    for (const [i, amount] of ["110.00", "34.25"].entries()) {
      const job = await add("shipments", {
        customer: client.id,
        origin: "CNPVG",
        destination: "DEFRA",
        mode: "air",
        equipment: "LOOSE",
        quantity: 8,
        weight: "85.2",
        reference: "ORDER-" + ref + i,
      })
      const ap = await add("charges", {
        shipment: job.id,
        direction: "AP",
        party: vendor,
        item: "Handling",
        currency: "EUR",
        amount,
      })
      const reference = "OV" + ref + i
      const b = await add("bills", {
        reference,
        issue_on: day(-10),
        due_on: day(12),
        lines: [{ charge: ap.id, amount, version: ap.version, tax: i === 0 ? "10.00" : "3.25" }],
        evidence: "Original invoice",
        submit: true,
      })
      await verify("bills/" + b.id + "/approve", {}, b.version)
      bills.push({ id: b.id, reference, job: job.number })
    }
    const body = [
      "Supplier," + vendor,
      "Credit note no,CN-" + ref,
      "Issue date," + day(),
      "Currency,EUR",
      "Total,-56.25",
      "Original invoice,Job,Item,Amount,Tax",
      bills[0].reference + "," + bills[0].job + ",Handling,-22,-2",
      bills[1].reference + "," + bills[1].job + ",Handling,-34.25,-3.25",
    ].join("\n")
    await p.goto("/payables")
    await open(p, "收录账单")
    await field(dialog(p), "file").setInputFiles({
      name: "credit.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(body),
    })
    await save(p, "收录并读取")
    await expect(field(p, "original-1")).toHaveValue(bills[1].reference)
    await expect(field(p, "total")).toHaveValue("56.25")
    await expect(p.locator(".ap-grid")).toContainText("负数或括号")
    const url = p.url()
    await button(p, "匹配原应付账单").click()
    await expect(p.locator(".ap-credit-line")).toHaveCount(2)
    await expect(p.locator(".ap-credit-line").first()).toContainText("88.00")
    await p.setViewportSize({ width: 375, height: 800 })
    await fit(p)
    await field(p, "evidence").fill("Supplier discount")
    await button(p, "提交整份贷项复核").click()
    await expect(p.locator(".ap-credit")).toContainText("等待独立复核")
    await expect(button(p, "批准整份贷项")).toHaveCount(0)
    await fit(p)
    await peer.goto("/bills/" + bills[0].id)
    await expect(button(peer, "批准更正")).toHaveCount(0)
    await link(peer, "核对并处理整份贷项").click()
    await expect(peer).toHaveURL(url)
    await expect(peer.locator(".ap-part")).toHaveCount(2)
    await expect(peer.locator(".ap-credit")).toContainText("整单冲销")
    await open(peer, "批准整份贷项", { reason: "Two originals checked" })
    await save(peer, "确认处理")
    await expect(peer.locator(".ap-credit")).toContainText("已冲减")
    expect((await currentRecord(peer, "/bills/" + bills[0].id)).balance).toBe("88.00")
    expect((await currentRecord(peer, "/bills/" + bills[1].id)).state).toBe("void")
  } finally {
    await peer.close()
  }
})
