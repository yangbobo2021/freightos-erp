// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { test, button, fill, colleague, currentRecord, peerAccess, unique, fit } from "./support"
import { day } from "../src/labels"

async function enter(p: Page, name: string) {
  await button(p, "接受邀请").click()
  await expect(p.locator(".workspace-button")).toHaveText(name)
  await expect(p).toHaveURL(/\/$/)
  await p.reload()
  await expect(p.locator(".workspace-button")).toHaveText(name)
}

test("returning staff open the exact rejoined office even when its membership is older than another", async ({
  page,
  add,
  browser,
}) => {
  const home = (await currentRecord(page, "/offices")).current
  const officeName = "Tamarind " + unique()
  const branch = await add(
    "offices",
    {
      action: "branch",
      code: "LA" + unique(),
      name: officeName,
      country: "US",
      time_zone: "America/Los_Angeles",
      base_currency: home.base_currency,
    },
    home.version,
  )
  const local = await peerAccess(page, branch.id)
  const p = await colleague(browser, add, "ops")
  try {
    const id = (await (await p.request.get("/api/session/")).json()).user.id
    const member = (await currentRecord(page, "/team")).find((m: { user: number }) => m.user === id)
    await p.goto("/")
    await expect(p.locator(".workspace-button")).toHaveText(home.name)
    const second = await local("team", { action: "invite", role: "finance" })
    // No full load when a new invitation only changes the URL fragment.
    await p.goto("/#invite=" + second.token)
    await enter(p, officeName)
    await add("team", { action: "member", role: "ops", id: member.id, active: false }, member.version)
    const invitation = await add("team", { action: "invite", role: "viewer" })
    await p.goto("/shipments")
    await p.goto("/#invite=" + invitation.token)
    await enter(p, home.name)
    const session = await (await p.request.get("/api/session/")).json()
    expect(session.workspaces.map((w: { id: number; role: string }) => [w.id, w.role])).toEqual([
      [home.id, "viewer"],
      [branch.id, "finance"],
    ])
    await p.locator(".workspace-button").click()
    await button(p.locator(".space-select .popover"), officeName).click()
    await expect(p.locator(".workspace-button")).toHaveText(officeName)
    await p.locator(".workspace-button").click()
    await button(p.locator(".space-select .popover"), home.name).click()
    await expect(p.locator(".workspace-button")).toHaveText(home.name)
  } finally {
    await p.close()
  }
})

test("claiming two pending customer invitations opens each subject while retaining separate scopes", async ({
  add,
  browser,
}) => {
  const username = "client." + unique().toLowerCase() + "@example.org"
  const setup = async () => {
    const name = "Rondo " + unique()
    const org = await add("customers", { name })
    const granting = await add("client-access", {
      action: "invite",
      scope: "account",
      customer: org.id,
      username,
      contact: "Rina",
      permissions: ["track"],
      until: day(21),
      evidence: "Company letter",
    })
    return { name, granting }
  }
  const p = await browser.newPage({ viewport: { width: 375, height: 812 } })
  try {
    const first = await setup()
    await p.goto("/client/#client=" + first.granting.token)
    await fill(p, { username, name: "Rina", password: "Portal-case-" + unique() })
    await button(p, "接受邀请").click()
    await expect(p.locator("h1")).toHaveText("等待货代核实身份")
    await expect(p.locator(".portal-identity")).toContainText(first.name)
    const second = await setup()
    await p.goto("/client/#client=" + second.granting.token)
    await button(p, "接受邀请").click()
    const switcher = p.getByLabel("切换客户授权")
    await expect(switcher).toHaveValue(String(second.granting.id))
    await expect(switcher.locator("option:checked")).toContainText(second.name)
    await expect(p.locator("h1")).toHaveText("等待货代核实身份")
    await fit(p)
    await p.reload()
    await expect(switcher).toHaveValue(String(second.granting.id))
    const profile = await (await p.request.get("/api/session/")).json()
    expect(
      profile.portals.map((x: { permissions: string[]; state: string }) => [x.state, x.permissions]),
    ).toEqual([
      ["pending", []],
      ["pending", []],
    ])
    await switcher.selectOption(String(first.granting.id))
    await expect(switcher.locator("option:checked")).toContainText(first.name)
    await expect(p.locator("h1")).toHaveText("等待货代核实身份")
  } finally {
    await p.close()
  }
})

test("Choose the last office on a short phone and return by name or code", async ({ browser, add }) => {
  const p = await colleague(browser, add, "admin")
  try {
    const make = await peerAccess(p)
    const home = (await currentRecord(p, "/offices")).current
    const key = unique()
    for (let n = 1; n <= 9; n++) {
      await make(
        "offices",
        {
          action: "company",
          name: "海澜国际供应链服务有限公司 · 华东第" + n + "营业部 " + key,
          code: "HZ" + n + key,
          country: "CN",
          time_zone: "Asia/Shanghai",
          base_currency: "CNY",
        },
        home.version,
      )
    }
    await p.setViewportSize({ width: 375, height: 520 })
    await p.goto("/")
    const opener = p.locator(".workspace-button")
    await expect(opener).toHaveText(home.name)
    await opener.click()
    const menu = p.locator(".space-select .popover")
    const choices = menu.getByRole("button")
    const search = menu.getByRole("searchbox", { name: "搜索机构名称或代码" })
    await expect(choices).toHaveCount(10)
    expect(await menu.evaluate((el) => el.getBoundingClientRect().bottom <= innerHeight)).toBe(true)
    expect(await menu.locator(".office-list").evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(
      true,
    )
    await expect(choices.last()).toContainText("管理员")
    await choices.last().click()
    const last = "海澜国际供应链服务有限公司 · 华东第9营业部 " + key
    await expect(opener).toHaveText(last)
    await p.reload()
    await expect(opener).toHaveText(last)
    await opener.click()
    await search.fill("第3营业部")
    await expect(choices).toHaveCount(1)
    await expect(choices).toContainText("HZ3" + key)
    await search.fill("此机构不存在")
    await expect(menu.getByRole("status")).toHaveText("未找到匹配的机构")
    await search.press("Escape")
    await expect(opener).toBeFocused()
    await opener.click()
    await expect(search).toHaveValue("")
    if (process.env.PORTFOLD_ACCEPTANCE_IMAGES === "1")
      await p.screenshot({ path: "../.local/companion-offices.png", animations: "disabled" })
    await expect(menu.locator("[aria-current]")).toBeInViewport({ ratio: 1 })
    await search.fill(("HZ2" + key).toLowerCase())
    await expect(choices).toHaveCount(1)
    await expect(choices).toContainText("第2营业部")
    await search.fill(home.name)
    await search.press("ArrowDown")
    await expect(button(menu, home.name)).toBeFocused()
    await p.keyboard.press("Enter")
    await expect(opener).toHaveText(home.name)
    await fit(p)
  } finally {
    await p.close()
  }
})
