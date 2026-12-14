// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { day } from "../src/labels"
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
  // The office data and the account refresh can arrive in either order.
  let ready!: () => void, resume!: () => void
  const criteria = new Promise<void>((resolve) => {
    ready = resolve
  })
  const account = new Promise<void>((resolve) => {
    resume = resolve
  })
  await p.route("**/api/session/", async (route) => {
    const response = await route.fetch()
    const json = await response.json()
    json.user.name = "Zoe"
    await account
    await route.fulfill({ response, json })
  })
  await p.route("**/api/performance/branches/?meta=1", async (route) => {
    await criteria
    await route.continue()
  })
  const waiting = p.waitForRequest(
    (r) =>
      r.url().endsWith("/api/performance/branches/?meta=1") && r.headers()["accept-language"] === "en",
  )
  await button(p, "个人菜单").click()
  await button(p, "English").click()
  const modal = dialog(p)
  try {
    await waiting
    await expect(button(p, "Edit scope")).toHaveCount(0)
    ready()
    await button(p, "Edit scope").click()
    await field(modal, "report").selectOption("profit")
  } finally {
    ready()
    resume()
  }
  await expect(p.locator(".profile .avatar")).toHaveText("Z")
  await expect(field(modal, "report")).toHaveValue("profit")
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
async function book(local: Add, channel: string) {
  const id = unique()
  const lane = { origin: "CNSHA", destination: "DEHAM" }
  const customer = await local("customers", { name: "Cargo " + id })
  const sailing = await local("consols", {
    ...lane,
    voyage: id,
    carrier: "Horizon",
    vessel: "Seabird",
    etd: day(4),
    eta: day(20),
    mbl: "M-" + id,
  })
  const job = await local("shipments", {
    ...lane,
    quantity: 1,
    equipment: "20GP",
    customer: customer.id,
    goods: "Fittings",
    packages: 9,
    weight: "240",
    volume: 4,
    hbl: "H-" + id,
    shipper: "Workshop",
    consignee: "Buyer",
    ready_on: day(-3),
  })
  const booking = await local("work/ocean-bookings/0/new", {
    consol: sailing.id,
    service_ref: "Order " + id,
    service: "fcl",
    equipment: "20GP",
    max_weight: "1000",
    max_volume: "20",
    shipper: "Factory",
    consignee: "Merchants",
    terms: "Instructions",
  })
  const path = booking.link.slice(1)
  await local(path + "/attach", { items: [{ shipment: job.id }], evidence: "Space booked" }, 1)
  await local(
    path + "/request",
    { at: day(-2) + "T06:00:00+08:00", via: channel, evidence: "Submission receipt " + id },
    2,
  )
}

test("Compare manual sea booking shares against the weighted total across two selected branches", async ({
  page: p,
  add,
}) => {
  const home = (await currentRecord(p, "/offices")).current
  const branch = async (code: string, country: string, zone: string, channels: string[]) => {
    const name = "Service " + code
    const w = await add(
      "offices",
      { action: "branch", code, name, country, time_zone: zone, base_currency: home.base_currency },
      home.version,
    )
    const local = await peerAccess(p, w.id)
    for (const channel of channels) await book(local, channel)
    return { label: code + " · " + name, row: p.locator("#office-" + w.id) }
  }
  const e = await branch("SG" + unique(), "SG", "Asia/Singapore", ["exchange"])
  const m = await branch("CN" + unique(), "CN", "Asia/Shanghai", ["portal", "manual", "unknown"])
  await p.goto("/analytics/branches")
  await button(p, "清空选择").click()
  for (const office of [m, e]) await p.getByRole("checkbox", { name: office.label }).check()
  await field(p, "report").selectOption("ocean")
  await field(p, "metric").selectOption("manual_share")
  await button(p, "查看对照").click()
  await expect(p.locator(".br-summary")).toContainText("66.67%")
  await expect(p.locator(".br-summary")).toContainText("2 / 3")
  await expect(m.row).toContainText("较整体 +33.33 个百分点")
  await expect(e.row).toContainText("较整体 −66.67 个百分点")
  await p.getByLabel("排序依据").selectOption("gap")
  await expect(p.locator(".br-table").first().locator("tbody tr").first()).toContainText(e.label)
  await button(p, "分析变化").click()
  await button(dialog(p), "哪些分支低于整体？").click()
  const answer = dialog(p).locator(".answer-basis").last()
  await expect(answer).toContainText("-66.67 个百分点")
  await expect(answer).toContainText("0 / 1")
  await answer.locator("li a").first().click()
  await expect(e.row).toHaveClass(/br-focus/)
  await p.setViewportSize({ width: 375, height: 812 })
  await fit(p)
  await expect(e.row).toContainText("较整体 −66.67 个百分点")
  await button(p, e.label + " · 核对本期").click()
  await button(dialog(p), "切换并核对").click()
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
  await expect(p.locator(".mt-kpis [aria-pressed=true]")).toContainText("人工提交比例")
})
