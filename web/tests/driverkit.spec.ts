// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { test, colleague, fit, field, dialog, save, open, button, link, fill, unique } from "./support"
import { startTrip, tripFixture } from "./trips"
import { inMinutes, fileEvidence } from "./road"

async function store(p: Page, f: Awaited<ReturnType<typeof tripFixture>>) {
  const pass = unique() + unique()
  await p.setViewportSize({ width: 370, height: 820 })
  await p.goto(f.url)
  await link(p, "准备离线作业").click()
  await expect(p.locator(".kit-entry")).toContainText(f.run.heading)
  await fill(p, { pass, repeat: pass })
  await button(p, "加密保存").click()
  await expect(p.locator(".kit-stop")).toContainText("A" + f.id)
  await fit(p)
  await p.context().setOffline(true)
  await expect(p.locator("header").first()).toContainText("已离线")
  return pass
}

async function event(
  p: Page,
  name: string,
  time: number,
  site: string,
  extra: Record<string, string> = {},
) {
  await open(p, name, { site, at: inMinutes(time).slice(0, 16), ...fileEvidence, ...extra })
  await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
}

test("reopen encrypted trip offline, then retry a lost receipt with one handover", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  const mobile = await colleague(browser, add, "driver")
  const context = mobile.context()
  try {
    const f = await tripFixture(p, add, manager, mobile)
    await startTrip(f)
    const code = await store(mobile, f)
    const site = "A" + f.id
    await event(mobile, "登记到场", -104, site, { km: "50000" })
    await save(mobile, "存入待补传")
    await event(mobile, "开始交接", -100, site)
    await save(mobile, "存入待补传")
    await event(mobile, "确认交接批次", -94, site, {
      pieces: "4",
      reference: "KIT07",
      order: f.item.number,
      witness: "Ian Gray",
    })
    const pad = dialog(mobile).getByLabel("手写签名")
    await pad.scrollIntoViewIfNeeded()
    const box = (await pad.boundingBox())!
    await mobile.mouse.move(box.x + 20, box.y + 38)
    await mobile.mouse.down()
    await mobile.mouse.move(box.x + 90, box.y + 10, { steps: 10 })
    await mobile.mouse.move(box.x + 150, box.y + 55, { steps: 10 })
    await mobile.mouse.up()
    await field(dialog(mobile), "authorised").check()
    await save(mobile, "存入待补传")
    await expect(mobile.getByRole("status")).toContainText("待补传 · 3")
    expect((await f.info(f.url)).content.extra.stop).toBe("planned")
    await mobile.reload()
    await expect(mobile.locator("h1")).toHaveText("解锁离线记录")
    await expect(mobile.locator("body")).not.toContainText(f.run.heading)
    await fill(mobile, { pass: unique() + unique() })
    await button(mobile, "解锁").click()
    await expect(mobile.getByRole("alert")).toContainText("无法解锁")
    await fill(mobile, { pass: code })
    await button(mobile, "解锁").click()
    await expect(mobile.getByRole("status")).toContainText("待补传 · 3")
    await mobile.locator(".kit-log summary").last().click()
    await expect(mobile.getByAltText("手写签名")).toBeVisible()
    await event(mobile, "确认离场", -91, site)
    await save(mobile, "存入待补传")
    await expect(mobile.locator(".kit-stop")).toContainText("B" + f.id)
    await fit(mobile)
    const attempts: string[] = []
    await mobile.route("**/api/field/*/kit/*/handover/", async (route) => {
      attempts.push(route.request().headers()["idempotency-key"])
      if (attempts.length === 1) {
        const result = await route.fetch()
        expect(result.ok()).toBeTruthy()
        await route.abort("failed")
      } else await route.continue()
    })
    await context.setOffline(false)
    await expect(mobile.getByRole("alert")).toBeVisible()
    await expect(mobile.getByRole("status")).toContainText("待补传 · 2")
    await button(mobile, "立即补传").click()
    await expect(mobile.locator(".kit-log .posted")).toHaveCount(4)
    await expect(mobile.getByAltText("手写签名")).toHaveCount(0)
    expect(attempts).toHaveLength(2)
    expect(attempts[0]).toEqual(attempts[1])
    expect((await f.info(f.url)).content.extra.current).toBe(2)
    await p.goto(f.item.link)
    const proof = p
      .getByRole("table", { name: "交接回执" })
      .getByRole("row")
      .filter({ hasText: "KIT07" })
    await expect(proof).toHaveCount(1)
    await proof.getByRole("link").first().click()
    await expect(p.locator(".work-proof img")).toHaveCount(1)
    await open(mobile, "移除本机记录", { confirm: f.run.heading })
    await save(mobile, "确认移除")
    await expect(mobile.locator("h1")).toHaveText("本机暂无离线记录")
  } finally {
    await context.setOffline(false)
    await mobile.close()
    await manager.close()
  }
})

test("hold later records if the live stop changed while disconnected", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  const mobile = await colleague(browser, add, "driver")
  const context = mobile.context()
  try {
    const f = await tripFixture(p, add, manager, mobile)
    const step = await startTrip(f)
    await store(mobile, f)
    const site = "A" + f.id
    await event(mobile, "登记到场", -104, site, { km: "50000" })
    await save(mobile, "存入待补传")
    await event(mobile, "开始交接", -100, site)
    await save(mobile, "存入待补传")
    await step("arrive", -105, { site, sequence: 1, km: 50000 })
    await context.setOffline(false)
    await expect(mobile.getByRole("alert")).toContainText("版本冲突")
    await expect(mobile.getByRole("status")).toContainText("待补传 · 2")
    expect((await f.info(f.url)).content.extra.stop).toBe("arrived")
  } finally {
    await context.setOffline(false)
    await mobile.close()
    await manager.close()
  }
})

test("correct a rejected offline timestamp before uploading dependent entries", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  const mobile = await colleague(browser, add, "driver")
  const context = mobile.context()
  try {
    const f = await tripFixture(p, add, manager, mobile)
    await startTrip(f)
    await store(mobile, f)
    const site = "A" + f.id
    await event(mobile, "登记到场", 30, site, { km: "50000" })
    await save(mobile, "存入待补传")
    await context.setOffline(false)
    await expect(mobile.locator(".kit-log summary")).toContainText("未通过")
    await mobile.locator(".kit-log summary").click()
    await open(mobile, "修正并重传", { at: inMinutes(-103).slice(0, 16) })
    await save(mobile, "存入待补传")
    await expect(mobile.locator(".kit-log .posted")).toHaveCount(1)
    expect((await f.info(f.url)).content.extra.stop).toBe("arrived")
  } finally {
    await context.setOffline(false)
    await mobile.close()
    await manager.close()
  }
})

test("do not post stored entries after switching the driver identity", async ({
  page: p,
  add,
  browser,
}) => {
  const manager = await colleague(browser, add, "manager")
  const mobile = await colleague(browser, add, "driver")
  const context = mobile.context()
  try {
    const f = await tripFixture(p, add, manager, mobile)
    await startTrip(f)
    const pass = await store(mobile, f)
    await event(mobile, "登记到场", -104, "A" + f.id, { km: "50000" })
    await save(mobile, "存入待补传")
    await button(mobile, "锁定").click()
    await expect(button(mobile, "解锁")).toBeVisible()
    await context.setOffline(false)
    const change = async (data: object) => {
      const profile = await (await mobile.request.get("/api/session/")).json()
      const r = await mobile.request.post("/api/session/", {
        headers: { "X-CSRFToken": profile.csrf },
        data,
      })
      expect(r.ok()).toBeTruthy()
    }
    await change({ action: "logout" })
    const { token } = await add("team", { action: "invite", role: "driver" })
    await change({
      action: "join",
      token,
      name: "Second driver",
      username: "peer." + unique().toLowerCase(),
      password: unique() + unique() + unique(),
    })
    let posts = 0
    mobile.on("request", (r) => {
      if (r.method() === "POST" && r.url().includes("/kit/")) posts++
    })
    await fill(mobile, { pass })
    await button(mobile, "解锁").click()
    await expect(mobile.getByRole("alert")).toContainText("司机账号重新登录")
    expect(posts).toBe(0)
    expect((await f.info(f.url)).content.extra.stop).toBe("planned")
  } finally {
    await context.setOffline(false)
    await mobile.close()
    await manager.close()
  }
})
