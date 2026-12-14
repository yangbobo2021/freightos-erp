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
