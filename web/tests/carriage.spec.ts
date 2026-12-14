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
  colleague,
} from "./support"
import { day } from "../src/labels"

test("Carrier waybill, final mile exception and partial receipts close a parcel job without a fleet", async ({
  page: p,
  add,
  browser,
}) => {
  test.slow()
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
      ready_at: at(title === "上门取货" ? 4 : 6),
      collect_by: at(title === "上门取货" ? 5 : 13),
      due_at: at(title === "上门取货" ? 6 : 17),
    })
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待交单")
    await action("登记交单", 2, { person: "Regional desk" })
    await action("承运确认", 3, { tracking })
    await expect(p.locator("h1 .badge")).toHaveText("已接受")
  }
  await order("上门取货", "C" + id)
  await action("登记提货", 4, { person: "Shipper" })
  await action("登记签收", 5, { person: "Origin depot", pieces: "3", receipt: "H" + id })
  await expect(p.locator("h1 .badge")).toHaveText("已交接")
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
  await p.setViewportSize({ width: 1340, height: 880 })
  const accountant = await colleague(browser, add, "accountant")
  try {
    for (const [side, party, item, amount] of [
      ["AR", "Sora " + id, "Door to door", "88.20"],
      ["AP", "New Leaf " + id, "Three legs", "56.40"],
    ]) {
      await p.goto(url + "?tab=charges")
      await open(p, "新增费用")
      await field(dialog(p), "direction").selectOption(side)
      await field(dialog(p), "currency").selectOption("CNY")
      await fill(dialog(p), { party, item, amount })
      await save(p, "保存")
      const line = p.locator("tbody tr").filter({ hasText: item })
      await line.getByRole("link").first().click()
      await expect(p).toHaveURL(/\/charges\/\d+$/)
      await expect(p.locator("main")).toContainText(item)
      const charge = p.url()
      await link(p, "合并制单").click()
      await p.locator(".bill-candidate").filter({ hasText: party }).click()
      await fill(p, {
        reference: side + "-" + id,
        due_on: day(7),
        evidence: "Approved transport terms and receipt P2",
      })
      await p.getByLabel("保存后送交他人复核").check()
      await button(p, "保存并送审").click()
      await expect(p.locator(".bill-tag")).toHaveText("待复核")
      await expect(button(p, "复核并入账")).toHaveCount(0)
      await accountant.goto(p.url())
      await open(accountant, "复核并入账")
      await save(accountant, "复核并入账")
      await expect(accountant.locator(".bill-tag")).toHaveText("已开立")
      await expect(accountant.locator(".bill-facts")).toContainText("CNY " + amount)
      if (side === "AR") {
        await p.goto(url)
        await expect(p.locator(".job-checks")).toContainText("未核销")
      }
      await p.goto(charge)
      await open(p, side === "AR" ? "登记收款" : "登记付款", { reference: "POST-" + side + id })
      await save(p)
      await expect(p.locator("h1 .badge")).toHaveText("已结清")
      await accountant.reload()
      await expect(accountant.locator(".bill-tag")).toHaveText("已结清")
    }
    await accountant.goto("/analytics?report=profit&currency=CNY&f_customer=" + c.id)
    await expect(accountant.locator(".mt-kpis [aria-pressed=true] b")).toHaveText("31.80")
    await button(accountant, "核对").click()
    await expect(dialog(accountant)).toContainText(j.number)
    await expect(dialog(accountant).locator('a[href^="/charges/"]')).toHaveCount(2)
    await button(dialog(accountant), "关闭").click()
    await button(accountant, "追问报表").click()
    const question = dialog(accountant).getByLabel("业务问题")
    await question.fill("近30天业务毛利按客户")
    await question.press("Enter")
    await expect(dialog(accountant).locator(".prose").last()).toContainText("31.80")
    await expect(dialog(accountant).locator(".answer-basis")).toContainText(j.number)
  } finally {
    await accountant.close()
  }
  await p.goto(url)
  await expect(p.locator(".job-checks")).toContainText("可提交结案")
  await open(p, "结案", {
    occurred_on: day(),
    evidence: "All three pieces delivered and both balances reconciled",
  })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已结案")
  expect(
    (await currentRecord(p, url)).carrier_orders.map((r: { received: number }) => r.received),
  ).toEqual([3, 3, 3])
})

test("Compare provider offers before dispatch, get independent pricing approval and reuse an estimate", async ({
  page: p,
  add,
  browser,
}) => {
  const id = unique(),
    party = "Alder " + id
  const c = await add("customers", { name: "Tides " + id })
  const j = await add("shipments", {
    mode: "road",
    direction: "domestic",
    origin: "CNCAN",
    destination: "CNFOC",
    equipment: "FTL",
    quantity: 1,
    goods: "Pulp",
    packages: 3,
    weight: "7020",
    customer: c.id,
  })
  const c1 = await add("charges", {
    shipment: j.id,
    party,
    direction: "AP",
    currency: "USD",
    item: "Collection",
    amount: "710.25",
  })
  const at = (h: number) => day(2) + "T" + String(h).padStart(2, "0") + ":00"
  await p.goto("/work/carrier-orders?shipment=" + j.id)
  await open(p, "安排承运")
  await button(dialog(p), "查看方案").click()
  await button(p.locator(".work-choice").filter({ hasText: "上门取货" }), "核对方案").click()
  await fill(dialog(p), {
    carrier: party,
    service: "Door",
    collect: "Quay",
    contact: "Terminal",
    ready_at: at(7),
    collect_by: at(9),
    due_at: at(14),
  })
  await save(p, "保存")
  await open(p, "承运比价")
  await fill(dialog(p), {
    "quotes-0-quote": "RA-" + id,
    "quotes-0-amount": "710.25",
    "quotes-0-expires": day(3),
  })
  await button(dialog(p), "添加行").click()
  await fill(dialog(p), {
    "quotes-1-carrier": "Other Yard",
    "quotes-1-service": "Late transport",
    "quotes-1-quote": "RB-" + id,
    "quotes-1-amount": "600.50",
    "quotes-1-eta": at(20),
    "quotes-1-expires": day(3),
  })
  await button(dialog(p), "查看方案").click()
  const choice = p.locator(".work-choice")
  await expect(choice.first()).toContainText(party)
  await expect(choice.last()).toContainText("超出约定")
  await button(choice.first(), "核对方案").click()
  await fill(dialog(p), { rationale: "Appointment takes priority" })
  await save(p)
  await expect(p.locator(".work-board")).toContainText("待核价")
  const path = new URL(p.url()).pathname
  const f = await colleague(browser, add, "finance")
  try {
    await f.goto(path)
    await open(f, "复核承运报价", { decision_note: "Agreed cost" })
    await field(dialog(f), "decision").selectOption("approve")
    await save(f)
    await p.reload()
    await open(p, "登记交单", {
      person: "Certified channel",
      at: day(-1) + "T13:00",
      evidence: "Dispatch log",
    })
    await save(p)
    await open(p, "承运确认", { tracking: "A" + id, at: day(-1) + "T14:00", evidence: "Acknowledged" })
    await save(p)
    await f.reload()
    await open(f, "核对应付")
    await button(dialog(f), "查看方案").click()
    await expect(f.locator(".work-choice")).toHaveCount(1)
    await expect(f.locator(".work-choice")).toContainText(c1.number)
    await button(dialog(f), "核对方案").click()
    await fill(dialog(f), { basis: "Verified no further items on this invoice" })
    await save(f)
    await expect(f.locator(".work-board")).toContainText("已关联应付")
    await link(f, c1.number).click()
    await expect(f.locator("h1")).toContainText(c1.number)
    await f.getByRole("link", { name: /^承运委托 · CT/ }).click()
    await expect(f).toHaveURL(new RegExp(path + "$"))
    expect((await currentRecord(f, path)).content.extra.price.new).toBe(false)
    await f.goto("/performance?report=carriercost&currency=USD&q=" + c1.number)
    await expect(f.locator(".mt-kpis")).toContainText("710.25")
    await expect(f.locator(".mt-records tbody tr")).toHaveCount(1)
    await button(f, "核对").click()
    await expect(dialog(f)).toContainText(c1.number)
    await button(dialog(f), "关闭").click()
    await f.goto("/performance?report=carriage&q=A" + id)
    await expect(f.locator(".mt-kpis")).toContainText("交付准时率")
    await expect(f.locator(".mt-records tbody tr")).toHaveCount(1)
    await f.setViewportSize({ width: 390, height: 840 })
    await fit(f)
  } finally {
    await f.context().close()
  }
})
