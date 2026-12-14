// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import {
  test,
  button,
  link,
  fit,
  field,
  dialog,
  unique,
  currentRecord,
  peerAccess,
  type Add,
} from "./support"

async function location(page: Page, add: Add) {
  const home = (await currentRecord(page, "/offices")).current
  const name = "Pacific Desk " + unique(),
    code = "LAX" + unique()
  const office = await add(
    "offices",
    {
      action: "branch",
      code,
      name,
      country: "US",
      time_zone: "America/Los_Angeles",
      base_currency: home.base_currency,
    },
    home.version,
  )
  const local = await peerAccess(page, office.id)
  const handle = await local("customers", { name: "Cascade " + unique() })
  const job = () =>
    local("shipments", {
      customer: handle.id,
      origin: "CNPVG",
      destination: "USLAX",
      mode: "air",
      quantity: 1,
      equipment: "LOOSE",
      weight: "124.351",
      packages: 3,
    })
  const original = await job()
  await page.goto("/analytics")
  await link(page, "分支对照").click()
  const label = code + " · " + name
  const check = page.getByRole("checkbox", { name: label })
  await expect(button(page, "查看对照")).toBeDisabled()
  await check.check()
  await button(page, "查看对照").click()
  const row = page.locator("#office-" + office.id)
  await expect(row).toContainText("America/Los_Angeles")
  await expect(row.locator("td b").first()).toHaveText("1")
  return { home, office, local, label, original, job, row }
}

test("Compare selected offices, follow local questions and explicitly switch into the exact shipment report", async ({
  page: p,
  add,
}) => {
  const { office, label, original, row } = await location(p, add)
  await button(p, "分析变化").click()
  const chat = dialog(p)
  await expect(chat.locator(".answer-basis")).toContainText(label)
  await expect(button(chat, "按编号查件")).toHaveCount(0)
  await button(chat, "按地区比较").click()
  await expect(chat.locator(".answer-basis").last()).toContainText("美国")
  await chat.locator(".answer-basis").last().getByRole("link").filter({ hasText: "美国" }).click()
  await expect(p.locator("#region-US")).toHaveClass(/br-focus/)
  const download = p.waitForEvent("download")
  await button(p, "导出对照").click()
  const book = await download
  expect(book.suggestedFilename()).toMatch(/portfold-offices-volume-jobs-.*\.xlsx$/)
  expect(await book.failure()).toBeNull()
  await button(p, "修改范围").click()
  const edit = dialog(p)
  await edit.locator(".br-more summary").click()
  await field(edit, "f_mode").selectOption("air")
  await button(edit, "查看对照").click()
  await expect(p.locator(".br-tags")).toContainText("空运")
  await p.setViewportSize({ width: 375, height: 812 })
  await fit(p)
  await expect(row).toBeVisible()
  const clipped = await p
    .locator(".br-table tbody :is(th,td)")
    .evaluateAll((elements) =>
      elements.some((n) => n.clientHeight + 1 < n.scrollHeight || n.clientWidth + 1 < n.scrollWidth),
    )
  expect(clipped).toBeFalsy()
  await button(p, label + " · 核对本期").click()
  await expect(dialog(p)).toContainText("America/Los_Angeles")
  await button(dialog(p), "切换并核对").click()
  await expect(p).toHaveURL(new RegExp("/analytics/office/" + office.id + "[?].*f_mode=air"))
  await expect(p.locator(".mt-records")).toContainText(original.number)
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
  await fit(p)
  await link(p, "返回分支对照").click()
  await expect(row).toHaveClass(/br-focus/)
  await expect(p.locator(".br-tags")).toContainText("空运")
  await fit(p)
})

test("Refresh stale branches before export and review original currency comparisons in English", async ({
  page: p,
  add,
}) => {
  const { local, row, original, label, job } = await location(p, add)
  await button(p, label + " · 核对上期").click()
  await job()
  await button(dialog(p), "切换并核对").click()
  await expect(dialog(p).getByRole("alert")).toContainText("刷新")
  await button(dialog(p), "取消").click()
  await button(p, "导出对照").click()
  await expect(p.locator(".br-page").getByRole("alert")).toContainText("刷新")
  await button(p, "刷新对照").click()
  await expect(row.locator("td b").first()).toHaveText("2")
  for (const [direction, amount, currency] of [
    ["AR", "105.00", "USD"],
    ["AP", "60.00", "USD"],
    ["AP", "4200", "JPY"],
  ]) {
    await local("charges", {
      shipment: original.id,
      item: "Freight",
      party: "Cascade",
      direction,
      amount,
      currency,
    })
  }
  await button(p, "个人菜单").click()
  await button(p, "English").click()
  await button(p, "Edit scope").click()
  const modal = dialog(p)
  await field(modal, "report").selectOption("profit")
  await field(modal, "metric").selectOption("profit")
  await field(modal, "currency").selectOption("USD")
  await button(modal, "Compare offices").click()
  await expect(row).toContainText("45.00 USD")
  await expect(row).toContainText("JPY")
  await button(p, "Analyze changes").click()
  const chat = dialog(p)
  await expect(chat.locator(".answer-basis").first()).toContainText("USD")
  await button(chat, "Highest this period?").click()
  await expect(chat.locator(".answer-basis")).toHaveCount(2)
  await expect(chat.locator(".answer-basis").last()).toContainText(label)
  await link(chat.locator(".answer-basis").last(), "Open comparison").click()
  await expect(p).toHaveURL(/currency=USD/)
  await p.setViewportSize({ width: 375, height: 812 })
  await button(p, "Edit scope").click()
  await fit(p)
  await button(dialog(p), "Cancel").click()
  await fit(p)
})
