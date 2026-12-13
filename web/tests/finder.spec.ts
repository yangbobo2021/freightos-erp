// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, unique, button, dialog, fit } from "./support"
import { day } from "../src/labels"

test("look up a spaced air master, refine results and open the selected source by keyboard", async ({
  page: p,
  add,
}) => {
  const name = "Spring Air " + unique()
  const client = await add("customers", { name })
  const lane = { origin: "CNPVG", destination: "DEFRA", mode: "air" }
  const data = await add("consols", {
    ...lane,
    carrier: name,
    vessel: "B777",
    voyage: "K610",
    mbl: "325-00000011",
    etd: day(2),
    eta: day(3),
  })
  const house = "SP-" + unique()
  const job = await add("shipments", {
    ...lane,
    consol: data.id,
    customer: client.id,
    hbl: house,
    quantity: 1,
    equipment: "LOOSE",
    weight: "12.4",
    volume: "0.25",
    packages: 6,
    goods: "Books",
    shipper: "Shanghai export",
    consignee: "Transit GmbH",
  })
  const file = await add("work/air-files/0/new", {
    consol: data.id,
    origin_agent: "Shanghai export",
    destination_agent: "Transit GmbH",
    prealert: "EU-4",
    pieces: 6,
    weight: "12.4",
    volume: "0.25",
  })
  await p.goto("/")
  await button(p, "全局搜索").click()
  const box = dialog(p).getByRole("combobox")
  await box.fill("325 00000011")
  const hits = dialog(p).getByRole("option")
  await expect(hits).toHaveCount(4)
  await expect(hits.first()).toContainText("主单号")
  await expect(hits.filter({ hasText: "航空档案" })).toHaveAttribute("href", file.link)
  await button(dialog(p), "业务资料").click()
  await expect(dialog(p)).toContainText("没有匹配结果")
  await button(dialog(p), "运输").click()
  await expect(hits).toHaveCount(4)
  await box.fill(house)
  await box.press("Enter")
  await expect(hits).toHaveCount(2)
  await expect(hits.first()).toHaveAttribute("href", "/shipments/" + job.id)
  await box.press("ArrowDown")
  await expect(hits.nth(1)).toHaveAttribute("aria-selected", "true")
  await box.press("Enter")
  await expect(p).toHaveURL(new RegExp(file.link + "$"))
  await expect(p.locator(".work-board")).toContainText(house)
  await p.setViewportSize({ width: 375, height: 740 })
  await p.keyboard.press("Control+k")
  await box.fill(name)
  await expect(hits.filter({ hasText: data.number }).first()).toBeVisible()
  await fit(p)
  await expect
    .poll(() => dialog(p).evaluate((x) => x.scrollWidth - x.clientWidth))
    .toBeLessThanOrEqual(1)
  await box.press("Escape")
  await expect(dialog(p)).toHaveCount(0)
})
