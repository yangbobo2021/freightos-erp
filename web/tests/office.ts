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
  await dialog(p).getByRole("button").filter({ hasText: name }).click()
}
