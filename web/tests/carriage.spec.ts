// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  link,
  field,
  dialog,
  open,
  save,
  fill,
  fit,
  unique,
  currentRecord,
} from "./support"
import { day } from "../src/labels"

test("Carrier waybill, final mile exception and partial receipts close a parcel job without a fleet", async ({
  page: p,
  add,
}) => {
  const id = unique()
  const c = await add("customers", { name: "Sora " + id })
  const j = await add("shipments", {
    mode: "parcel",
    direction: "domestic",
    origin: "CNCAN",
    destination: "CNFOC",
    equipment: "PIECE",
    quantity: 1,
    goods: "Paper",
    packages: 3,
    weight: "7",
    customer: c.id,
  })
  const url = "/shipments/" + j.id
  const at = (n: number) => day(-2) + "T" + String(n).padStart(2, "0") + ":00"
  const action = async (title: string, n: number, facts: Record<string, string> = {}) => {
    await open(p, title, { at: at(n), evidence: title + " · " + id, ...facts })
    await save(p)
  }
  const order = async (title: string, tracking: string) => {
    await p.goto(url + "?tab=legs")
    await link(p, "安排提送与承运").click()
    await open(p, "安排承运")
    await expect(field(dialog(p), "shipment")).toHaveValue(new RegExp(j.number))
    await button(dialog(p), "查看方案").click()
    await button(p.locator(".work-choice").filter({ hasText: title }), "核对方案").click()
    await fill(dialog(p), {
      carrier: "New Leaf " + id,
      service: "Next day",
      collect: "Site A",
      deliver: "Site B",
      contact: "Warehouse no. 7",
      ready_at: at(6),
      collect_by: at(13),
      due_at: at(17),
    })
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待交单")
    await action("登记交单", 2, { person: "Regional desk" })
    await action("承运确认", 3, { tracking })
    await expect(p.locator("h1 .badge")).toHaveText("已接受")
  }
  await order("干线直运", "W" + id)
  await action("登记运输单据", 4, { run: "Lot 27" })
  await p.goto(url)
  await open(p, "登记装载", { occurred_on: day(-2), evidence: "Manifest " + id })
  await save(p)
  await link(p, "核对承运交接").click()
  await action("登记提货", 6, { person: "Linehaul desk" })
  await action("登记签收", 10, { person: "Hub desk", pieces: "3", receipt: "G" + id })
  await expect(p.locator("h1 .badge")).toHaveText("已交接")
  expect((await currentRecord(p, url)).stage).toBe("arrived")
  await p.setViewportSize({ width: 390, height: 840 })
  await order("末端派送", "F" + id)
  await action("登记提货", 11, { person: "Hub desk" })
  await open(p, "异常暂停", { at: at(12), evidence: "Receivers not yet available" })
  await field(dialog(p), "incident").selectOption("delay")
  await save(p)
  await expect(button(p, "登记签收")).toHaveCount(0)
  await action("确认处理结果", 13, { forecast: at(18) })
  await action("登记签收", 14, { person: "Receiver A", pieces: "1", receipt: "P1" })
  await p.goto(url + "?tab=legs")
  await expect(p.locator(".carriage-list")).toContainText("1 / 3")
  await expect(p.locator(".carriage-list")).toContainText("F" + id)
  await fit(p)
  await link(p, "核对承运交接").click()
  await action("登记签收", 17, { person: "Receiver B", pieces: "2", receipt: "P2" })
  await expect(p.locator("h1 .badge")).toHaveText("已交接")
  await fit(p)
  await p.goto(url)
  await open(p, "结案", { occurred_on: day(), evidence: "All three pieces delivered" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已结案")
  expect(
    (await currentRecord(p, url)).carrier_orders.map((r: { received: number }) => r.received),
  ).toEqual([3, 3])
})
