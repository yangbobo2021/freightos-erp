// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, field, fit, colleague, dialog, unique, link } from "./support"

test("share an operations preset and re-open its filters as another role without private views", async ({
  page: p,
  add,
  browser,
}) => {
  const title = "Inbound team " + unique()
  const party = "Boreal " + unique()
  const privateName = "Personal " + unique()
  const customer = await add("customers", { name: party })
  const job = await add("shipments", {
    customer: customer.id,
    mode: "air",
    direction: "import",
    origin: "DEHAM",
    destination: "CNPVG",
    equipment: "LOOSE",
    quantity: 2,
    weight: "42.72",
    reference: unique(),
  })
  await p.goto(
    "/analytics?report=volume&f_direction=import&f_mode=air&metric=kg&group=customer&f_customer=" +
      customer.id,
  )
  await expect(p.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("42.720")
  await button(p, "常用分析").click()
  await button(dialog(p), "保存当前视图").click()
  await field(dialog(p), "title").fill(privateName)
  await button(dialog(p), "保存视图").click()
  await expect(dialog(p)).toContainText(privateName)
  await button(dialog(p), "保存当前视图").click()
  await field(dialog(p), "title").fill(title)
  await field(dialog(p), "audience").selectOption("ops")
  await field(dialog(p), "window").selectOption("month")
  await button(dialog(p), "保存视图").click()
  await expect(dialog(p)).toContainText(title)
  await button(dialog(p), "关闭").click()
  const other = await colleague(browser, add, "ops")
  try {
    await other.goto("/performance")
    await button(other, "常用分析").click()
    await expect(dialog(other)).toContainText(title)
    await expect(dialog(other)).not.toContainText(privateName)
    await expect(dialog(other)).not.toContainText("毛利")
    await expect(button(other, "移除视图 " + title)).toHaveCount(0)
    await dialog(other).getByText(title, { exact: true }).click()
    await expect(other.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("42.720")
    await expect(link(other, job.number)).toBeVisible()
    await expect(other.locator(".mt-chips")).toContainText(party)
    const doc = other.waitForEvent("download")
    await button(other, "导出分析").click()
    expect((await doc).suggestedFilename()).toMatch(/^Analysis-volume-.*xlsx$/)
    await other.setViewportSize({ width: 375, height: 820 })
    await fit(other)
    await button(other, "常用分析").click()
    await expect(dialog(other)).toContainText("空运待确认舱位")
    await fit(other)
  } finally {
    await other.close()
  }
  await button(p, "常用分析").click()
  await button(dialog(p), "移除视图 " + title).click()
  await button(dialog(p), "确认移除").click()
  await expect(dialog(p)).not.toContainText(title)
  await expect(dialog(p)).toContainText(privateName)
  await button(dialog(p), "更新视图 " + privateName).click()
  await field(dialog(p), "title").fill("Updated " + privateName)
  await button(dialog(p), "确认更新").click()
  await expect(dialog(p)).toContainText("Updated " + privateName)
})

test("block export of an obsolete result and refresh before downloading", async ({ page: p, add }) => {
  const customer = await add("customers", { name: "Recheck " + unique() })
  const params = {
    customer: customer.id,
    origin: "CNSHA",
    destination: "NLRTM",
    equipment: "20GP",
    quantity: 1,
  }
  await add("shipments", params)
  await p.goto("/analytics?report=volume&f_customer=" + customer.id)
  await expect(p.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("1")
  await add("shipments", { ...params, reference: unique() })
  await button(p, "导出分析").click()
  await expect(p.getByText(/请刷新分析再导出/)).toBeVisible()
  await button(p, "刷新").click()
  await expect(p.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("2")
  const doc = p.waitForEvent("download")
  await button(p, "导出分析").click()
  expect(await (await doc).failure()).toBeNull()
})
