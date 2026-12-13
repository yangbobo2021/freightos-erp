// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { readFileSync } from "node:fs"
import { test, button, fit, unique, link } from "./support"
import { day } from "../src/labels"

test("Follow a narrow shipment list to the selected record and export only the current search", async ({
  page: p,
  add,
}) => {
  const tag = unique()
  const party = "Port " + tag + " " + "Marine".repeat(10)
  const customer = await add("customers", { name: party })
  const lane = { mode: "air", origin: "CNPVG", destination: "DEFRA" }
  const master = await add("consols", {
    ...lane,
    carrier: "Atlantic " + tag,
    vessel: "A330",
    voyage: "TC1",
    etd: day(),
    eta: day(2),
    mbl: "M-" + tag,
  })
  const ids = []
  for (const name of ["West", "East"])
    ids.push(
      await add("shipments", {
        ...lane,
        consol: master.id,
        customer: customer.id,
        hbl: name + "-" + tag,
        reference: tag,
        equipment: "LOOSE",
        quantity: 1,
        weight: "15",
      }),
    )
  await p.goto("/shipments?q=" + tag)
  const rows = p.locator(".records tbody tr")
  await expect(rows).toHaveCount(2)
  await p.setViewportSize({ width: 320, height: 754 })
  const target = rows.filter({ hasText: ids[0].number })
  const more = button(target, "展开 " + ids[0].number)
  const house = target.locator('[data-col="分单号"]')
  await expect(house).toBeHidden()
  await more.click()
  await expect(house).toBeVisible()
  await expect(house).toHaveText("WEST-" + tag)
  await expect(target).toContainText(party)
  await expect(rows.locator(".record-more button[aria-expanded=true]")).toHaveCount(1)
  await fit(p)
  expect(
    await p
      .locator(".record-width, .records tbody td:visible")
      .evaluateAll((list) => list.every((n) => n.scrollWidth <= n.clientWidth + 1)),
  ).toBe(true)
  await link(p, ids[0].number).click()
  await expect(p).toHaveURL("/shipments/" + ids[0].id)
  await p.goBack()
  await expect(rows).toHaveCount(2)
  let release!: () => void
  const delayed = new Promise<void>((ok) => {
    release = ok
  })
  await p.route("**/api/shipments/**", async (route) => {
    if (new URL(route.request().url()).searchParams.get("q") === "East-" + tag) await delayed
    await route.continue()
  })
  const csv = button(p, "导出 CSV")
  try {
    await p.getByLabel("搜索单票业务").fill("East-" + tag)
    await expect(csv).toBeDisabled()
    await expect(rows).toHaveCount(0)
  } finally {
    release()
  }
  await expect(rows).toHaveCount(1)
  const download = p.waitForEvent("download")
  await csv.click()
  const result = readFileSync(await (await download).path(), "utf8")
  expect(result).toContain("EAST-" + tag)
  expect(result).not.toContain("WEST-" + tag)
  await p.setViewportSize({ width: 1380, height: 850 })
  await p.locator(".lang").click()
  await expect(rows.getByRole("button")).toHaveCount(0)
  await expect(rows.locator('[data-col="House no."]')).toBeVisible()
  await p.setViewportSize({ width: 360, height: 785 })
  await button(p, "Expand " + ids[1].number).click()
  await expect(rows.locator('[data-col="House no."]')).toBeVisible()
  await p.goto("/consols?q=" + tag)
  const summary = rows.filter({ hasText: master.number })
  await button(summary, "Expand " + master.number).click()
  await expect(summary.locator('[data-col="Master no."]')).toHaveText("M-" + tag)
  await fit(p)
})
