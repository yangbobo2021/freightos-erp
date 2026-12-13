// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, button, colleague, currentRecord, dialog, fit, unique } from "./support"

test("Review the active team on a phone without opening freight or permission tools", async ({
  page: p,
  browser,
  add,
}) => {
  const people = await colleague(browser, add, "hr")
  const worker = await colleague(browser, add, "ops")
  try {
    const name = "Air booking " + unique()
    const account = (await (await worker.request.get("/api/session/")).json()).user
    const staff = await currentRecord(p, "/team")
    const person = staff.find((m: { username: string }) => m.username === account.username)
    await add("teams", {
      name,
      minutes: 360,
      urgent: 60,
      seats: [{ member: person.id, capacity: 12, away_until: day(1) }],
    })
    const customer = "PRIVATE " + unique()
    await add("customers", { name: customer })
    const calls = new Set<string>()
    people.on("request", (r) => {
      const path = new URL(r.url()).pathname
      if (path.startsWith("/api/")) calls.add(path)
    })
    await people.goto("/shipments")
    await expect(people).toHaveURL("/people")
    const area = people.locator(".personnel")
    await expect(area).toContainText(name)
    await expect(area).toContainText(day(1))
    const active = staff.filter((person: { active: boolean }) => person.active)
    await expect(area.locator("li")).toHaveCount(active.length)
    for (const employee of active) await expect(area).toContainText(employee.username)
    await expect(button(people, "打开助手")).toHaveCount(0)
    await expect(button(people, "调整权限")).toHaveCount(0)
    await expect(people.locator("body")).not.toContainText(customer)
    await people.setViewportSize({ width: 375, height: 760 })
    await people.getByLabel("检索人员").fill(name)
    await expect(area.locator("li")).toHaveCount(1)
    await expect(area).toContainText(account.username)
    await people.getByLabel("筛选岗位").selectOption("hr")
    await expect(area).toContainText("没有符合条件的成员")
    await people.getByLabel("筛选岗位").selectOption("ops")
    await button(people, "EN").click()
    await expect(area).toContainText("Away through")
    await fit(people)
    await button(people, "Change password").click()
    await button(dialog(people), "Close").click()
    expect([...calls].filter((path) => !["/api/session/", "/api/team/"].includes(path))).toEqual([])
    await add("team", { action: "member", id: person.id, role: "ops", active: false })
    await button(people, "Refresh members").click()
    await expect(area).toContainText("No matching members")
    await expect(area).not.toContainText(account.username)
    await fit(people)
  } finally {
    await people.close()
    await worker.close()
  }
})
