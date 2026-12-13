// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, dialog, save, unique, fit, fill, colleague, peerAccess } from "./support"
import { day } from "../src/labels"

test("Select open charges across pages and recheck the whole account on a competing receipt", async ({
  page: p,
  add,
  browser,
}) => {
  test.setTimeout(100000)
  const id = unique(),
    party = "Mosaic " + id
  const company = await add("customers", { name: party })
  const job = await add("shipments", {
    customer: company.id,
    origin: "CNPVG",
    destination: "DEHAM",
    mode: "air",
    equipment: "LOOSE",
    quantity: 1,
  })
  const fees = []
  for (let n = 0; n < 51; n++) {
    const c = await add("charges", {
      shipment: job.id,
      direction: "AR",
      currency: "KWD",
      party,
      item: "Air handling " + n,
      amount: "1.001",
    })
    fees.push(
      await add(
        "charges/" + c.id + "/invoice",
        { invoice: "OPEN-" + id + "-" + n, due_on: day(-1), issue_on: day(-3) },
        c.version,
      ),
    )
  }
  const invoice = (i: number) => "OPEN-" + id + "-" + i
  await p.goto("/aging?direction=AR&currency=KWD&party=" + encodeURIComponent(party))
  const table = p.locator(".open-account")
  const rows = table.locator("tbody tr")
  const search = p.getByLabel("查找未结明细")
  await expect(rows).toHaveCount(50)
  await expect(table).toContainText("51.051")
  await rows.first().getByRole("checkbox").check()
  await button(table, "下一页").click()
  await expect(rows).toHaveCount(1)
  await expect(rows).toContainText(invoice(50))
  await expect(button(table, "合并核销 · 1")).toBeEnabled()
  await rows.first().getByRole("checkbox").check()
  await expect(table.locator(".account-selection")).toContainText("2.002")
  const pending: string[] = []
  p.on("request", (req) => {
    const uri = new URL(req.url())
    if (uri.pathname === "/api/aging/" && !uri.searchParams.has("output"))
      pending.push(uri.searchParams.get("q") || "")
  })
  await search.fill(invoice(39))
  await expect(rows).toContainText([invoice(39)])
  expect(pending).toContain(invoice(39))
  expect(pending).not.toContain("")
  await expect(table.locator(".account-tools")).toContainText("1.001")
  await expect(table).toContainText("51.051")
  const file = p.waitForEvent("download")
  await button(table, "导出全部").click()
  expect((await file).suggestedFilename()).toContain("open-AR-KWD")
  await p.evaluate(() => {
    window.print = () => {
      const lines = document.querySelectorAll(".open-account tbody tr")
      document.body.dataset.printLines = String(lines.length)
      document.body.dataset.printLast = lines[lines.length - 1]?.textContent || ""
    }
  })
  await button(table, "打印对账单").click()
  await expect(p.locator("body")).toHaveAttribute("data-print-lines", "51")
  await expect(p.locator("body")).toHaveAttribute("data-print-last", new RegExp(invoice(50)))
  await expect(rows).toHaveCount(1)
  const peer = await colleague(browser, add, "accountant")
  try {
    const bank = await peerAccess(peer)
    await bank(
      "charges/" + fees[15].id + "/pay",
      { paid_on: day(), reference: "OTHER-" + id, amount: "0.201" },
      fees[15].version,
    )
    await button(table, "打印对账单").click()
    await expect(table.getByRole("alert")).toContainText("选择已失效")
    await expect(button(table, "合并核销 · 0")).toBeDisabled()
    await expect(table).toContainText("50.850")
  } finally {
    await peer.close()
  }
  await rows.first().getByRole("checkbox").check()
  await search.fill("")
  await expect(rows).toHaveCount(50)
  await button(table, "下一页").click()
  await expect(rows).toHaveCount(1)
  await rows.first().getByRole("checkbox").check()
  await p.setViewportSize({ width: 390, height: 820 })
  await fit(p)
  await expect(table.locator(".open-balance")).toBeInViewport()
  const top = await table.locator("thead input").boundingBox()
  const detail = await rows.first().locator("input").boundingBox()
  expect(top?.x).toBe(detail?.x)
  await expect(table.locator(".open-due")).toBeInViewport()
  expect(
    await table.locator(".table-wrap").evaluate((el) => el.scrollWidth - el.clientWidth),
  ).toBeLessThanOrEqual(1)
  await button(table, "合并核销 · 2").click()
  await expect(dialog(p)).toContainText(invoice(39))
  await expect(dialog(p)).toContainText(invoice(50))
  await expect(dialog(p).locator("input[name=amount]")).toHaveValue("2.002")
  await fill(dialog(p), { reference: "SET-" + id })
  await save(p, "确认核销")
  await expect(p).toHaveURL(/remittances\/\d+$/)
  await expect(p.locator("tbody tr")).toHaveCount(2)
  await expect(p.locator(".details")).toContainText("2.002")
  await fit(p)
})
