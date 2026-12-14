// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, dialog, link, fit, field, save, colleague } from "./support"
import { signedDelivery } from "./signed"

test("Check delivered unbilled amounts across the report, assistant, fee and current billing run", async ({
  page: p,
  add,
  browser,
}) => {
  const { party, job, first, second, report } = await signedDelivery(add)
  await p.goto(report)
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(2)
  await expect(p.locator(".mt-kpis")).toContainText("1,105.11")
  await expect(p.locator(".mt-kpis")).toContainText("8.00")
  await expect(p.locator(".mt-rank").filter({ hasText: "未制单" })).toHaveCount(1)
  await p.getByLabel("分组维度").selectOption("wait_bucket")
  await p.locator(".mt-rank").filter({ hasText: "8–14 天" }).click()
  await expect(p.locator(".mt-subset")).toContainText("8–14 天")
  await button(p.locator("tr").filter({ hasText: first.number }), "核对").click()
  await expect(dialog(p)).toContainText(job.number)
  await expect(dialog(p)).toContainText("USD 860.11")
  await expect(link(dialog(p), "核对制单")).toHaveAttribute("href", "/bills/new?charge=" + first.id)
  await button(dialog(p), "关闭").click()
  await button(p, "追问报表").click()
  const input = dialog(p).getByLabel("业务问题")
  await input.fill("签收待开金额按制单进度")
  await input.press("Enter")
  await expect(dialog(p).locator(".answer-basis")).toHaveCount(1)
  await expect(dialog(p).locator(".prose").last()).toContainText("USD 1105.11")
  await button(dialog(p), "关闭").click()
  await p.goto("/bill-runs?milestone=delivered&party=" + encodeURIComponent(party))
  await p.getByLabel("选择费用 " + first.number).check()
  await button(p, "预览并送审").click()
  await field(dialog(p), "evidence").fill("Approved schedule")
  await dialog(p).getByRole("checkbox").check()
  await save(p, "确认送审")
  await expect(p.locator(".run-bill")).toHaveCount(1)
  const run = await p.locator("h1").innerText()
  await link(p, "当前费用构成 · USD").click()
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
  await expect(link(p, first.number)).toBeVisible()
  await expect(p.locator(".mt-records")).toContainText("860.11")
  await button(p, "核对").click()
  await expect(link(dialog(p), run)).toBeVisible()
  await link(dialog(p), run).click()
  await expect(p.locator(".run-original")).toContainText("Approved schedule")
  await p.goto(report)
  await expect(p.locator(".mt-rank").filter({ hasText: "待复核" })).toHaveCount(1)
  await p.locator(".mt-rank").filter({ hasText: "未制单" }).click()
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
  await expect(link(p, second.number)).toBeVisible()
  await p.locator(".lang").click()
  await expect(p.locator(".mt-records")).toContainText("Not drafted")
  await p.setViewportSize({ width: 375, height: 830 })
  await fit(p)
  const other = await colleague(browser, add, "ops")
  try {
    await other.goto("/performance?report=billflow")
    await expect(other.locator(".status-box")).toHaveCount(1)
    await expect(other.locator("body")).not.toContainText("860.11")
    await expect(button(other, "签收与应收开立")).toHaveCount(0)
  } finally {
    await other.close()
  }
})
