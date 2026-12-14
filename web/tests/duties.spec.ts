// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import {
  test,
  unique,
  button,
  field,
  dialog,
  currentRecord,
  link,
  colleague,
  fit,
  save,
} from "./support"
import { day } from "../src/labels"
import type { Member } from "../src/types"

test("office handovers preserve original deadlines and refresh stale recommendations", async ({
  page: p,
  add,
  browser,
}) => {
  const prior = await colleague(browser, add, "ops")
  const next = await colleague(browser, add, "ops")
  const read = await colleague(browser, add, "viewer")
  try {
    const people: Member[] = await currentRecord(p, "/team")
    async function person(page: Page) {
      const session = await (await page.request.get("/api/session/")).json()
      return people.find((m) => m.username === session.user.username)!
    }
    const previous = await person(prior),
      recipient = await person(next),
      viewer = await person(read)
    const tag = unique()
    const customer = await add("customers", { name: "虹桥货代 " + tag })
    const job = await add("shipments", {
      mode: "air",
      direction: "import",
      quantity: 2,
      equipment: "LOOSE",
      category: "general",
      origin: "PVG",
      destination: "LAX",
      customer: customer.id,
      owner: previous.id,
    })
    const task = await add("tasks", {
      title: "核对机场到货 " + tag,
      owner: previous.id,
      due_on: day(-1),
      shipment: job.id,
    })
    await p.goto("/settings")
    const row = p.getByRole("row").filter({ hasText: "@" + previous.username })
    await button(row, "调整权限").click()
    await expect(link(dialog(p), "核对在办")).toBeVisible()
    await expect(dialog(p)).toContainText("2 项在办")
    await field(dialog(p), "active").uncheck()
    await save(p, "保存")
    await expect(row).toContainText("停用")
    await link(row, "交接").click()
    const work = p.locator(".duty-work")
    await expect(work).toContainText("只看责任缺口 · 2")
    await expect(work).toContainText("空运")
    await expect(work).toContainText("逾期")
    await p.getByLabel("查找在办工作").fill(task.number)
    await expect(link(work, job.number)).toHaveCount(0)
    await expect(link(work, task.number)).toBeVisible()
    await p.getByLabel("查找在办工作").fill("")
    await expect(link(work, job.number)).toBeVisible()
    await work.getByLabel("本页可交接", { exact: false }).check()
    await button(work, "预览交接").click()
    const target = dialog(p).locator("select")
    await expect(target.locator("option").filter({ hasText: viewer.username })).toHaveCount(0)
    await target.selectOption(String(recipient.id))
    await expect(dialog(p).locator(".duty-pair")).toContainText("0 → 2")
    await expect(dialog(p).locator(".duty-pair")).toContainText(recipient.username)
    await add("tasks", { title: "复核其他委托 " + tag, owner: recipient.id, due_on: day(2) })
    await dialog(p)
      .locator("textarea")
      .fill("当班交接 " + tag)
    await button(dialog(p), "确认交接").click()
    await expect(dialog(p)).toContainText("请重新预览")
    expect((await currentRecord(p, "/shipments/" + job.id)).owner).toBe(previous.id)
    await button(dialog(p), "重新预览").click()
    await expect(dialog(p)).toContainText("1 → 3")
    await expect(dialog(p).locator("textarea")).toHaveValue("当班交接 " + tag)
    await p.setViewportSize({ width: 375, height: 800 })
    await fit(p)
    await button(dialog(p), "确认交接").click()
    await expect(dialog(p)).toHaveAccessibleName("交接凭据")
    await expect(dialog(p)).toContainText("当班交接 " + tag)
    await expect(dialog(p)).toContainText(task.number)
    await fit(p)
    await button(dialog(p), "完成").click()
    await expect(work).toContainText("名下没有在办工作")
    await fit(p)
    const updated = await currentRecord(p, "/tasks/" + task.id)
    expect(updated.owner).toBe(recipient.id)
    expect(updated.due_on).toBe(day(-1))
    expect((await currentRecord(p, "/shipments/" + job.id)).owner).toBe(recipient.id)
    await link(work, "交接记录").click()
    await expect(p.locator(".duty-history")).toContainText("当班交接 " + tag)
    await fit(p)
    await p.setViewportSize({ width: 1370, height: 900 })
    await button(p, "EN").click()
    await expect(p.getByRole("heading", { name: "Handover history" })).toBeVisible()
    await p.locator(".duty-history .link").first().click()
    await expect(dialog(p)).toHaveAccessibleName("Handover record")
    await link(dialog(p), job.number).click()
    await expect(p).toHaveURL(new RegExp("/shipments/" + job.id + "$"))
  } finally {
    await Promise.all([prior.close(), next.close(), read.close()])
  }
})
