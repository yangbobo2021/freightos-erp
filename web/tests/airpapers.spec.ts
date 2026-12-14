// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { button, field, fit, test, unique, type Add } from "./support"
import { day } from "../src/labels"

async function direct(add: Add, prefix: string, pieces: number) {
  const customer = await add("customers", { name: "Riverside " + unique() })
  const lane = { origin: "CNPVG", destination: "DEFRA", mode: "air" }
  const c = await add("consols", {
    ...lane,
    carrier: "Pine Air",
    vessel: "A330",
    voyage: "PN309",
    etd: day(4),
    eta: day(5),
    mbl: prefix + "-12345675",
  })
  const qty = { weight: "410", volume: "1.2" }
  const job = await add("shipments", {
    ...lane,
    ...qty,
    consol: c.id,
    customer: customer.id,
    quantity: 1,
    equipment: "LOOSE",
    goods: "Textiles",
    direct: true,
    packages: pieces,
    shipper: "Moda & Co.",
    consignee: "Konrad & Co.",
  })
  const file = await add("work/air-files/0/new", {
    ...qty,
    consol: c.id,
    pieces,
    origin_agent: "Yard",
    destination_agent: "Linden",
    prealert: unique(),
  })
  return { file, job }
}

test("print consecutive labels and reprint an individual piece from a direct master", async ({
  page: p,
  add,
}) => {
  const { file, job } = await direct(add, "763", 202)
  await p.goto(file.link)
  await button(p, "单据与打印").click()
  await expect(p.locator(".work-print")).toContainText("Moda & Co.")
  const docs = p.getByLabel("选择单据")
  await expect(docs.locator("option")).toHaveCount(3)
  await docs.selectOption({ label: "货物标签 · 763-12345675" })
  const labels = p.locator(".work-labels section")
  await expect(labels).toHaveCount(200)
  await expect(labels.last().getByRole("img")).toHaveAttribute("aria-label", job.number + "-00200")
  await button(p, "下一批标签").click()
  await expect(labels).toHaveCount(2)
  const code = job.number + "-00201"
  await expect(labels.first().getByRole("img")).toHaveAttribute("aria-label", code)
  await expect(labels.last()).toContainText("202 / 202")
  await expect(button(p, "下一批标签")).toBeDisabled()
  await p.setViewportSize({ width: 375, height: 812 })
  await fit(p)
  await field(p, "to").fill("201")
  await expect(labels).toHaveCount(1)
  await expect(labels.first().getByRole("img")).toHaveAttribute("aria-label", code)
  await button(p, "上一批标签").click()
  await expect(labels).toHaveCount(200)
  await field(p, "to").fill("201")
  await expect(button(p, "打印")).toBeDisabled()
  await expect(labels).toHaveCount(0)
  await button(p, "重置范围").click()
  await expect(labels).toHaveCount(200)
})
