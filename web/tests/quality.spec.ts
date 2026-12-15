// SPDX-FileCopyrightText: 2026 yangbobo2021
import { day } from "../src/labels"
import { expect } from "@playwright/test"
import { test, button, link, field, fit, unique } from "./support"

test("Active minutes follow a reviewed entry from mobile to quality and back to void", async ({
  page: p,
  add,
}) => {
  const customer = await add("customers", { name: "青沙进出口 " + unique() })
  const job = await add("shipments", {
    mode: "air",
    direction: "export",
    origin: "CNPVG",
    destination: "USLAX",
    customer: customer.id,
    incoterm: "DDP",
    equipment: "LOOSE",
    quantity: 1,
    weight: "410.5",
    reference: unique(),
    goods: "展示样机",
  })
  await p.setViewportSize({ width: 375, height: 812 })
  await p.goto("/shipments/" + job.id + "?tab=results")
  await button(p, "记录用时").click()
  const f = p.locator(".q-effort")
  await field(f, "minutes").fill("23")
  await field(f, "assisted").check()
  await field(f, "basis").fill("核对装箱单件重并更正")
  await fit(p)
  await button(f, "预览用时").click()
  await expect(f.locator("form")).toContainText("+23 min")
  await button(f, "返回修改").click()
  await field(f, "minutes").fill("21")
  await button(f, "预览用时").click()
  await expect(f.locator("form")).toContainText("+21 min")
  await button(f, "确认记录用时").click()
  await expect(f).toContainText("21 分钟")
  await link(p, "查看质量与成效").click()
  const dash = p.locator(".q-page")
  const entry = dash.locator(".q-line").filter({ hasText: job.number })
  await expect(entry).toContainText("助手参与 21")
  await expect(dash).toContainText("原建议采纳率")
  await expect(dash).toContainText("操作确认与执行")
  await fit(p)
  await p.setViewportSize({ width: 1512, height: 990 })
  const firstDay = day(-10)
  await field(dash, "start").fill(firstDay)
  await button(dash, "查看期间").click()
  await expect(link(dash, "逐版核对")).toHaveAttribute("href", new RegExp("from_on=" + firstDay))
  await expect(link(dash, "调用凭据")).toHaveAttribute("href", new RegExp("from_on=" + firstDay))
  await expect(entry).toContainText("21 min")
  await fit(p)
  if (process.env.PORTFOLD_ACCEPTANCE_IMAGES === "1")
    await p.screenshot({
      path: "../.local/companion-quality.png",
      animations: "disabled",
      fullPage: true,
    })
  await link(dash, job.number).click()
  await button(f, "作废用时").click()
  await field(f, "basis").fill("重复记录")
  await button(f, "预览用时").click()
  await expect(f.locator("form")).toContainText("−21 min")
  await button(f, "确认作废用时").click()
  await expect(f).toContainText("已作废 · 重复记录")
  await expect(f).toContainText("尚未填报")
  await link(p, "查看质量与成效").click()
  await expect(dash).toContainText("每票人工投入")
  await expect(entry).toHaveCount(0)
  for (const [name, report] of [
    ["调用凭据", "modeluse"],
    ["逐版核对", "advice"],
  ]) {
    const received = p.waitForResponse(
      (r) => r.url().includes("/api/performance/?") && r.url().includes("report=" + report),
    )
    await link(dash, name).click()
    const response = await received
    expect(response.ok(), (await response.text()).slice(0, 200)).toBeTruthy()
    expect((await response.json()).scope.from_on).toEqual(day(-29))
    await p.goBack()
    await expect(dash).toContainText("每票人工投入")
  }
})
