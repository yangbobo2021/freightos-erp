// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  colleague,
  currentRecord,
  dialog,
  field,
  fit,
  save,
  unique,
  type Add,
} from "./support"

async function incoming(add: Add) {
  const id = unique()
  const sender = id.toLowerCase() + "@example.org"
  const customer = await add("customers", { name: "Aster " + id, email: sender })
  const mail = (i: number) =>
    add("inbox", {
      subject: "Weekly replenishment shipment request " + i,
      body:
        "Please arrange our regular seasonal assortment for the upcoming promotion using last week's handling instructions. Please advise the latest options for batch " +
        i,
      sender,
    })
  const route = {
    mode: "air",
    direction: "import",
    category: "general",
    origin: "THBKK",
    destination: "CNCAN",
    equipment: "LOOSE",
    consignee: "Cloud Stores " + id,
    goods: "Reading lights",
    quantity: "2",
    volume: "1.4",
    packages: "4",
  }
  const history = []
  for (const n of [11, 12]) {
    const entry = await mail(n)
    history.push(
      await add(
        "inbox/" + entry.id + "/review",
        { fields: route, customer: customer.id },
        entry.version,
      ),
    )
  }
  return { customer, route, history, next: await mail(13) }
}

test("preserve manual edits when a reviewer stops reusing a recipient while another desk is working", async ({
  page: p,
  browser,
  add,
}) => {
  const { history, route, next } = await incoming(add)
  const desk = await colleague(browser, add, "ops")
  await desk.goto("/inbox/" + next.id)
  const panel = desk.locator(".recall-panel")
  await expect(panel.locator(".recall-scope")).toContainText("已查 2 份历史委托")
  await expect(panel.locator(".recall-row").filter({ hasText: "业务方向" })).toContainText("进口")
  await expect(panel.locator(".recall-row").filter({ hasText: "业务方向" }).locator("a")).toHaveCount(2)
  await panel.getByRole("button", { name: /关联客户并补全/ }).click()
  await expect(field(desk, "consignee")).toHaveValue(route.consignee)
  await expect(field(desk, "volume")).toHaveValue("")
  await field(desk, "goods").fill("Fixture kits")
  await panel
    .locator(".recall-row")
    .filter({ hasText: "目的地" })
    .getByRole("button", { name: "撤销填入" })
    .click()
  await expect(field(desk, "destination")).toHaveValue("")
  await expect(field(desk, "goods")).toHaveValue("Fixture kits")
  await p.goto("/inbox/" + history[0].id)
  await button(p, "设置历史引用").click()
  await dialog(p)
    .getByLabel(/收货人/)
    .check()
  await expect(dialog(p).getByLabel(/件数/)).toHaveCount(0)
  await field(dialog(p), "reason").fill("Only for the previous delivery")
  await save(p, "保存引用设置")
  await expect(p.locator(".recall-control")).toContainText("已暂停 · 收货人")
  await button(desk, "确认复核").click()
  await expect(desk.getByText(/历史依据已更新/)).toBeVisible()
  await expect(button(desk, "确认复核")).toBeDisabled()
  await button(desk, "清除沿用值").click()
  await expect(field(desk, "goods")).toHaveValue("Fixture kits")
  await expect(field(desk, "consignee")).toHaveValue("")
  await panel.locator(".recall-scope summary").click()
  await expect(panel.locator(".recall-scope")).toContainText("已暂停引用 · 收货人 × 1")
  await panel.getByRole("button", { name: /关联客户并补全/ }).click()
  await expect(field(desk, "consignee")).toHaveValue("")
  await button(desk, "确认复核").click()
  await expect(desk.locator(".recall-control")).toContainText("已沿用历史")
  const record = await currentRecord(p, "/inbox/" + next.id)
  expect(record.fields.goods).toBe("Fixture kits")
  expect(record.fields.consignee).toBeUndefined()
  expect(record.fields.packages).toBeUndefined()
  expect(record.history_setting.copied).toContain("destination")
  await desk.goto("/inbox/" + history[0].id)
  await expect(desk.locator(".recall-control")).toContainText("已暂停")
  await expect(button(desk, "设置历史引用")).toHaveCount(0)
  await expect(desk.getByText("Only for the previous delivery")).toHaveCount(0)
  await desk.close()
})

test("show scoped evidence on a bilingual planning page and restore one field at phone width", async ({
  page: p,
  add,
}) => {
  const { history, customer, next, route } = await incoming(add)
  const path = "inbox/" + history[0].id
  await add(
    path + "/history-fields",
    { revision: 0, disabled: ["consignee"], reason: "Recipient under review" },
    history[0].version,
  )
  await p.goto("/" + path)
  await p.locator(".lang").click()
  await p.setViewportSize({ width: 375, height: 812 })
  await button(p, "History settings").click()
  await dialog(p)
    .getByLabel(/Consignee/)
    .uncheck()
  await field(dialog(p), "reason").fill("Confirmed by the account")
  await save(p, "Save settings")
  await expect(p.locator(".recall-control")).toContainText("Confirmed by the account")
  await fit(p)
  const source = await currentRecord(p, "/" + path)
  expect(source.version).toBe(history[0].version)
  const plan = await add("briefs", {
    source: next.id,
    customer: customer.id,
    fields: { quantity: "1" },
    lang: "en",
  })
  await p.goto("/studio/" + plan.id)
  await p.locator(".recall-scope summary").click()
  await expect(p.locator(".recall-scope")).toContainText("2 comparable out of 2")
  const item = p.locator(".evidence-fields dd").filter({ hasText: route.consignee })
  await expect(item.locator("a")).toHaveCount(2)
  await expect(item).toContainText("Agreeing sources · 2")
  await expect(item).toContainText("v2")
  await expect(p.locator(".evidence-fields")).toContainText("Import")
  await fit(p)
  await add(
    path + "/history-fields",
    { revision: 2, disabled: ["consignee"], reason: "Confirm again" },
    history[0].version,
  )
  const pane = p.locator(".change-check")
  await button(pane, "Recheck").click()
  await expect(pane).toContainText("This proposal is out of date")
  await expect(
    pane.locator(".change-fact").filter({ hasText: "Field history Consignee" }),
  ).toContainText("2 matches")
  await fit(p)
})
