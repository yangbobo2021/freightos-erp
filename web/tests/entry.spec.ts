// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, open, dialog, field, fit, unique } from "./support"

test("Choose among similar customer names by keyboard, cancel a new search and clear explicitly", async ({
  page: p,
  add,
}) => {
  const tag = unique()
  for (let i = 0; i < 6; i++)
    await add("customers", { name: "江岸供应链 " + tag + " 第" + (i + 1) + "分部 " + "FL".repeat(21) })
  await p.goto("/shipments")
  await p.setViewportSize({ width: 360, height: 790 })
  await open(p, "新建单票")
  const d = dialog(p)
  const client = button(d, "客户")
  await client.press("ArrowDown")
  const input = d.getByRole("combobox", { name: "客户", exact: true })
  await expect(input).toBeFocused()
  const options = d.getByRole("listbox", { name: "客户" }).getByRole("option")
  await input.fill(tag)
  await expect(options).toHaveCount(6)
  await input.dispatchEvent("keydown", { key: "Enter", isComposing: true })
  await expect(input).toBeFocused()
  await expect(options.first()).toHaveAttribute("aria-selected", "true")
  for (const key of ["ArrowDown", "ArrowDown", "ArrowDown", "ArrowDown", "ArrowDown", "ArrowUp"])
    await input.press(key)
  const target = options.nth(4)
  await expect(input).toHaveAttribute("aria-activedescendant", (await target.getAttribute("id"))!)
  await expect(target).toBeInViewport({ ratio: 0.8 })
  await fit(p)
  expect(await target.evaluate((n) => n.scrollWidth - n.clientWidth)).toBeLessThanOrEqual(1)
  const chosen = (await target.innerText()).trim()
  await input.press("Enter")
  await expect(client).toBeFocused()
  await expect(client).toHaveText(chosen)
  await client.press("Enter")
  await input.fill(tag)
  await expect(options).toHaveCount(6)
  await input.fill(tag + "-none")
  await input.press("Enter")
  await expect(options).toHaveCount(0)
  await expect(d.locator(".picker")).toContainText("未找到符合条件")
  await input.press("Escape")
  await expect(client).toBeFocused()
  await expect(client).toHaveText(chosen)
  await client.press("Space")
  await input.press("Tab")
  await expect(input).toHaveCount(0)
  await expect(d).toBeVisible()
  await button(d, "清除选择").click()
  await expect(client).toHaveText("搜索并选择")
  await expect(client).toBeFocused()
})

test("Keep an ocean booking reference until another selection is confirmed in English", async ({
  page: p,
  add,
}) => {
  const a = await add("customers", { name: "Harbor " + unique() })
  const b = await add("customers", { name: "Harbor " + unique() })
  await p.goto("/work/ocean-bookings")
  await p.locator(".lang").click()
  await open(p, "New booking")
  const d = dialog(p)
  const customer = field(d, "customer")
  const options = d.locator(".work-options").getByRole("option")
  await customer.fill(a.number)
  await expect(options).toHaveCount(1)
  await expect(options.first()).toContainText(a.number)
  await customer.press("Enter")
  await expect(customer).toHaveValue(new RegExp(a.number))
  await customer.click()
  await customer.fill(b.number)
  await expect(options.first()).toContainText(b.number)
  await customer.press("Escape")
  await expect(customer).toHaveValue(new RegExp(a.number))
  await customer.press("ArrowDown")
  await customer.fill(a.number)
  await expect(options.first()).toContainText(a.number)
  // Exercise both the debounce gap and an actual outstanding request.
  // A new result may otherwise arrive and be legitimately selected before Enter.
  const target = (url: URL) =>
    url.pathname === "/api/work/ocean-bookings/0/new/customer/" && url.searchParams.get("q") === b.number
  let resume!: () => void
  const held = new Promise<void>((resolve) => {
    resume = resolve
  })
  await p.route(
    target,
    async (route) => {
      await held
      await route.continue()
    },
    { times: 1 },
  )
  const sent = p.waitForRequest((request) => target(new URL(request.url())))
  try {
    await customer.fill(b.number)
    await customer.press("Enter")
    await sent
    await expect(customer).toHaveAttribute("aria-expanded", "true")
    await expect(d.locator(".work-options")).toHaveAttribute("aria-busy", "true")
    await expect(options).toHaveCount(0)
    await customer.press("Enter")
    await expect(customer).toHaveValue(b.number)
    await expect(customer).toHaveAttribute("aria-expanded", "true")
  } finally {
    resume()
  }
  await expect(options.first()).toContainText(b.number)
  await customer.press("Enter")
  await expect(customer).toHaveValue(new RegExp(b.number))
  await customer.press("ArrowUp")
  await customer.press("Tab")
  await expect(customer).toHaveAttribute("aria-expanded", "false")
  await expect(customer).toHaveValue(new RegExp(b.number))
  await button(customer.locator("../.."), "Clear").click()
  await expect(customer).toHaveValue("")
  await customer.press("Escape")
  await expect(d).toBeVisible()
})
