// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  unique,
  button,
  link,
  colleague,
  dialog,
  open,
  save,
  field,
  fit,
  currentRecord,
} from "./support"
import { day } from "../src/labels"

test("assign a live task, record personal acceptance and revisit the decision", async ({
  page: p,
  add,
  browser,
}) => {
  const tag = unique(),
    name = "进出口跟单 " + tag
  const task = await add("tasks", { title: "确认到货预报 " + tag, due_on: day(2) })
  const peer = await colleague(browser, add, "ops")
  try {
    const profile = await currentRecord(p, "/teams")
    const session = await (await peer.request.get("/api/session/")).json()
    const operator = profile.people.find(
      (r: { username: string }) => r.username === session.user.username,
    )
    await add("teams", {
      name: "A second team " + tag,
      minutes: 960,
      urgent: 75,
      seats: [{ member: operator.id, capacity: 1 }],
    })
    await p.goto("/tasks")
    await link(p, "团队分派").click()
    await open(p, "新建团队", { name })
    await dialog(p).getByLabel("选择成员").selectOption(String(operator.id))
    await button(dialog(p), "加入团队").click()
    await dialog(p).getByLabel("在办上限").fill("1")
    let release!: () => void
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    await p.route("**/api/teams/", async (route) => {
      if (route.request().method() === "GET") await gate
      await route.continue()
    })
    try {
      await save(p, "保存")
      await expect(p.locator(".team-case")).toHaveCount(0)
      await expect(p.getByLabel("搜索任务")).toHaveCount(0)
    } finally {
      release()
    }
    await expect(p.getByLabel("经办团队", { exact: true }).locator("option:checked")).toHaveText(name)
    await expect(p.locator(".team-seat")).toContainText("0 / 1")
    await p.getByLabel("搜索任务").fill(tag)
    await expect(p.locator(".team-case")).toHaveCount(1)
    await p.getByRole("checkbox", { name: task.number }).check()
    await button(p, "建议分派").click()
    await dialog(p).locator("summary").click()
    await expect(dialog(p)).toContainText("同类样本不足")
    await save(p, "确认分派 · 1")
    await expect(p.locator(".team-seat")).toContainText("1 / 1")
    await peer.goto("/tasks/" + task.id)
    await expect(link(peer, "团队分派")).toHaveCount(0)
    await open(peer, "接手任务")
    await save(peer, "确认接手")
    await expect(button(peer, "接手任务")).toHaveCount(0)
    await open(peer, "完成任务", { resolution: "Receipt confirmed" })
    await save(peer)
    await button(p, "办理表现").click()
    await expect(p.locator(".team-outcome")).toContainText("已办结")
    await expect(p.locator(".team-summary")).toContainText("100%")
    await p.setViewportSize({ width: 375, height: 760 })
    await fit(p)
    await button(p, "分派依据").click()
    await expect(dialog(p)).toContainText("Reviewer · ops")
    await p.keyboard.press("Escape")
    await button(p, "分派队列").click()
    await expect(p.locator(".team-seat")).toContainText("0 / 1")
    await fit(p)
    await p.setViewportSize({ width: 1280, height: 800 })
    await link(p, "节点规则").click()
    await open(p, "新建规则", { title: "本组节点 " + tag })
    const team = (await currentRecord(p, "/teams")).teams.find((r: { name: string }) => r.name === name)
    await field(p, "team").selectOption(String(team.id))
    await field(p, "auto_assign").check()
    await expect(field(p, "owner")).toBeDisabled()
    await field(p, "active").uncheck()
    await save(p, "保存")
    await expect(p.locator(".details")).toContainText(name + " · 自动分派")
  } finally {
    await peer.close()
  }
})
