// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Page } from "@playwright/test"
import { button, currentRecord, dialog, peerAccess, unique, type Add } from "./support"
export async function pair(page: Page, add: Add) {
  const id = unique()
  const current = (await currentRecord(page, "/offices")).current
  const source = await add(
    "offices",
    {
      action: "company",
      name: "杨浦 " + id,
      code: "YP" + id,
      country: "CN",
      time_zone: "Asia/Shanghai",
      base_currency: "CNY",
    },
    current.version,
  )
  const target = await add(
    "offices",
    {
      action: "company",
      name: "湾区 " + id,
      code: "BA" + id,
      country: "US",
      time_zone: "America/Los_Angeles",
      base_currency: "USD",
    },
    current.version,
  )
  const a = await peerAccess(page, source.id),
    b = await peerAccess(page, target.id)
  const receiver = await a("customers", { name: "西岸代理", country: "US", relations: ["agent"] })
  const sender = await b("customers", { name: "上海始发代理", country: "CN", relations: ["agent"] })
  return { source, target, id, a, b, receiver, sender }
}

export async function selectAgent(p: Page, name: string) {
  await button(dialog(p), "从资料库选代理").click()
  await dialog(p).getByRole("option").filter({ hasText: name }).click()
}

export async function connected(page: Page, add: Add) {
  const group = await pair(page, add)
  const { a, b, id, receiver, sender } = group
  const scope = {
    modes: ["air", "ocean", "road", "multimodal", "rail", "parcel", "river"],
    fields: ["parties", "references", "master", "progress", "documents"],
  }
  const offer = await a("office-links", {
    ...scope,
    agent: receiver.id,
    country: "US",
    target: "BA" + id,
    kind: "group",
    until: "2038-12-31",
  })
  const result = await b(
    "office-links/join",
    { ...scope, agent: sender.id, code: offer.code, evidence: "Signed receiving terms" },
    offer.version,
  )
  const link = await a(
    "office-links/" + offer.id + "/confirm",
    { evidence: "Signed receiving terms" },
    result.version,
  )
  const client = await a("customers", { name: "本地客户甲" })
  const buyer = await b("customers", { name: "目的港客户乙" })
  return { ...group, link, client, buyer }
}

export async function release(p: Page, reviewer: Page, label: string) {
  await p.goto("/handover")
  await button(p, "准备交接").click()
  await button(dialog(p), "整份集运").click()
  await button(dialog(p), "关联集运").click()
  await dialog(p).locator(".picker button").filter({ hasText: label }).first().click()
  for (const value of ["master", "parties", "progress"])
    await dialog(p)
      .locator('input[value="' + value + '"]')
      .check()
  await button(dialog(p), "生成草稿").click()
  await p.waitForURL(/handover\/out\/\d+$/)
  await reviewer.goto("/handover/out")
  await reviewer
    .locator("article")
    .filter({ hasText: label })
    .getByRole("link", { name: "查看交接" })
    .click()
  await button(reviewer, "核准并发布").click()
  await dialog(reviewer).getByRole("checkbox").check()
  await dialog(reviewer).locator('[name="evidence"]').fill("发件内容已核")
  await button(dialog(reviewer), "核准并发布").click()
  await reviewer.getByRole("heading", { name: /待接收/ }).waitFor()
}
