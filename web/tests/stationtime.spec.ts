// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, fill, button, dialog, field, fit, save, unique } from "./support"
import { offsetsAt } from "../src/work/time"

test.use({ timezoneId: "Pacific/Honolulu" })

test("Use the airport clock at both ends and disambiguate a repeated hour", async ({ page: p, add }) => {
  expect(add).toBeDefined()
  expect(offsetsAt("2027-04-04T01:45", "Australia/Lord_Howe")).toEqual(["+11:00", "+10:30"])
  expect(offsetsAt("2027-10-03T02:15", "Australia/Lord_Howe")).toEqual([])
  expect(offsetsAt("2027-11-07T10:00", "Pacific/Kiritimati")).toEqual(["+14:00"])
  expect(offsetsAt("2027-11-07T10:00", "not/a/zone")).toBeNull()
  const code = "HM" + (10000 + parseInt(unique().slice(0, 4), 16))
  await p.goto("/work/flights")
  await open(p, "登记航班", {
    code,
    carrier: "Harbour Air",
    aircraft: "A330",
    origin: "PVG",
    destination: "JFK",
    cutoff: "2027-11-06T14:00",
    depart: "2027-11-06T17:30",
    arrive: "2027-03-14T02:15",
    pieces: "150",
    weight: "320",
    volume: "8",
    reference: "Space confirmation " + code,
  })
  const form = dialog(p)
  const feedback = (k: string) => field(form, k).locator("../..").locator("small")
  await expect(feedback("cutoff")).toContainText("Asia/Shanghai · UTC+08:00")
  await expect(feedback("arrive")).toContainText("当地没有这个时刻")
  await button(form, "保存").click()
  await expect(field(form, "arrive")).toHaveAttribute("aria-invalid", "true")
  await fill(form, { arrive: "2027-11-07T01:35" })
  await expect(feedback("arrive")).toContainText("-04:00 / -05:00")
  await fill(form, { destination: "KTM" })
  await expect(feedback("arrive")).toContainText("UTC+05:45")
  await fill(form, { destination: "CNJFK" })
  await expect(feedback("arrive")).toContainText("请先填写有效的机场代码")
  await fill(form, { destination: "JFK" })
  await expect(feedback("arrive")).toContainText("-04:00 / -05:00")
  await form.getByLabel("计划到达 · 时区").selectOption("-05:00")
  await expect(feedback("arrive")).toContainText("01:35 · America/New_York")
  await fill(form, { destination: "LAX" })
  await expect(feedback("arrive")).toContainText("23:35 · America/Los_Angeles")
  await expect(form.getByLabel("计划到达 · 时区")).toHaveValue("-05:00")
  await fill(form, { destination: "JFK" })
  await expect(feedback("arrive")).toContainText("America/New_York")
  await p.setViewportSize({ width: 390, height: 846 })
  await fit(p)
  const request = p.waitForRequest(
    (r) => r.method() === "POST" && r.url().endsWith("/work/flights/0/new/"),
  )
  await save(p, "保存")
  expect((await request).postDataJSON()).toMatchObject({
    cutoff: "2027-11-06T14:00+08:00",
    depart: "2027-11-06T17:30+08:00",
    arrive: "2027-11-07T01:35-05:00",
  })
  await expect(p.locator(".work-facts")).toContainText("2027-11-07 01:35 -0500")
  await p.setViewportSize({ width: 1260, height: 900 })
  await open(p, "核对班期变更", { arrive: "2027-11-07T04:30", evidence: "Retimed by ground agent" })
  await expect(feedback("arrive")).toContainText("America/New_York · UTC-05:00")
  await form.getByLabel("新到达 · 时区").selectOption("office")
  await expect(feedback("arrive")).toContainText("Asia/Shanghai · UTC+08:00")
  await form.getByLabel("新到达 · 时区").selectOption("station")
  await expect(feedback("arrive")).toContainText("America/New_York · UTC-05:00")
  await button(form, "查看方案").click()
  await expect(p.locator(".work-choice")).toContainText("2027-11-07 04:30 -0500")
  await button(form, "核对方案").click()
  await save(p)
  await expect(p.locator(".work-facts")).toContainText("2027-11-07 04:30 -0500")
})
