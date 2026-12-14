// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  button,
  colleague,
  currentRecord,
  dialog,
  field,
  fit,
  open,
  save,
  test,
  unique,
} from "./support"

test("Check the customer's arrival target on mobile and preserve evidence across roles and a stale edit", async ({
  page: p,
  add,
  browser,
}) => {
  const client = await add("customers", { name: "Kiln Paper " + unique() })
  const lane = { mode: "air", direction: "import", origin: "DEFRA", destination: "CNPVG" }
  const flight = await add("consols", {
    ...lane,
    vessel: "B7",
    voyage: "PF412",
    carrier: "Union Air",
    etd: day(2),
    eta: day(6),
  })
  const j = await add("shipments", {
    ...lane,
    customer: client.id,
    equipment: "LOOSE",
    quantity: 1,
    ready_on: day(1),
    consol: flight.id,
    booking: "PF-" + unique(),
  })
  const path = "/shipments/" + j.id
  await p.setViewportSize({ width: 390, height: 844 })
  await p.goto(path)
  const link = button(p, "到达要求")
  await link.focus()
  await p.keyboard.press("Enter")
  const d = dialog(p)
  await expect(field(d, "date")).toHaveAttribute("min", day(1))
  await field(d, "date").fill(day(4))
  await field(d, "evidence").fill("Order 503 · Friday receiving slot")
  await expect(d.locator(".term-preview")).toContainText(day(4))
  await fit(p)
  await save(p, "保存要求")
  const summary = p.locator(".client-commitment")
  await expect(summary).toContainText(day(4))
  await expect(summary).toContainText("计划晚于要求")
  await open(p, "核对来源", { date: day(7), evidence: "Unverified message" })
  await dialog(p).locator(".term-history summary").click()
  await expect(dialog(p)).toContainText("Order 503")
  await fit(p)
  const state = await currentRecord(p, path)
  await add(
    path.slice(1) + "/arrival-term/change",
    { date: day(5), evidence: "Revised order 505" },
    state.version,
  )
  await button(d, "保存要求").click()
  await expect(d.locator(".form-footer")).toContainText(/更|刷新|重新/)
  await expect(field(d, "evidence")).toHaveValue("Unverified message")
  await button(d, "取消").click()
  await p.reload()
  await expect(summary).toContainText(day(5))
  const reviewer = await colleague(browser, add, "auditor")
  try {
    await reviewer.goto(path)
    await button(reviewer, "核对来源").click()
    await dialog(reviewer).locator(".term-history summary").click()
    await expect(dialog(reviewer)).toContainText("Revised order 505")
    await expect(dialog(reviewer)).not.toContainText("Unverified message")
    await expect(field(dialog(reviewer), "date")).toHaveCount(0)
  } finally {
    await reviewer.close()
  }
  await button(p, "个人菜单").click()
  await button(p, "English").click()
  await expect(summary).toContainText("Planned late")
  await open(p, "Review sources", { evidence: "Buyer withdrew slot" })
  await d.locator('input[type="checkbox"]').check()
  await expect(d.locator(".term-preview")).toContainText("No target")
  await fit(p)
  await save(p, "Confirm withdrawal")
  await expect(summary).toHaveCount(0)
  await open(p, "Arrival target")
  await d.locator(".term-history summary").click()
  await expect(d).toContainText("Buyer withdrew slot")
  await expect(d).toContainText("Withdrawn")
  await expect(d.locator(".term-history li")).toHaveCount(3)
  await p.keyboard.press("Escape")
  await expect(p.locator("dialog[open]")).toHaveCount(0)
})
