// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { link, button, field, test, fit } from "./support"
import { portal, house } from "./client"
import { day } from "../src/labels"

test("client tracks their own freight across languages, filters and mobile", async ({
  browser,
  add,
}) => {
  const { customer, job, identity } = await house(add)
  const other = await house(add)
  const p = await portal(browser, add, customer.id, ["track"])
  try {
    await expect(p.locator("h1")).toHaveText("货物追踪")
    await expect(p.locator(".ct-entry")).toHaveCount(1)
    await expect(p.locator(".ct-entry")).toContainText(day(21))
    await expect(p.locator(".ct-entry")).toContainText("Ref-" + identity)
    await expect(p.locator(".ct-entry")).not.toContainText(other.job.number)
    await field(p, "q").fill("PRIVATE" + identity)
    await button(p, "搜索").click()
    await expect(p.getByText("当前范围内没有匹配的单票")).toBeVisible()
    await field(p, "q").fill("Ref-" + identity)
    await button(p, "搜索").click()
    await field(p, "mode").selectOption("ocean")
    await expect(p).toHaveURL(new RegExp("q=Ref-" + identity + "&mode=ocean"))
    await expect(link(p, job.number)).toBeVisible()
    await fit(p)
    await p.setViewportSize({ width: 360, height: 760 })
    await fit(p)
    await link(p, job.number).click()
    await expect(p.locator(".ct-facts")).toContainText("Orchid")
    await expect(p.locator(".ct-box li.recorded")).toHaveCount(1)
    for (const label of ["PRIVATE", "Hidden notes", "Internal proof", other.job.number])
      await expect(p.locator("main")).not.toContainText(label)
    await fit(p)
    await button(p, "EN").click()
    await expect(p.locator(".ct-route")).toContainText("Booked")
    await expect(p.locator(".ct-route")).toContainText("Expected arrival")
    await fit(p)
    for (const hit of [link(p, "Track freight").first(), link(p, "Track freight").last()]) {
      await expect(hit).toHaveAttribute(
        "href",
        new RegExp("/client/jobs\\?q=Ref-" + identity + "&mode=ocean"),
      )
    }
    await link(p, "Track freight").last().click()
    await expect(field(p, "q")).toHaveValue("Ref-" + identity)
    await expect(field(p, "mode")).toHaveValue("ocean")
    await expect(link(p, job.number)).toBeVisible()
    await fit(p)
  } finally {
    await p.close()
  }
})
