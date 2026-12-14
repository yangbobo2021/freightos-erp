// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  button,
  link,
  test,
  open,
  save,
  fit,
  field,
  fill,
  unique,
  dialog,
  currentRecord,
} from "./support"
import { portal } from "./client"

test("book air freight from instructions and revise the gross weight before the job is opened", async ({
  page: p,
  add,
  browser,
}) => {
  const id = unique(),
    party = await add("customers", { name: "Moss Paper " + id })
  const guest = await portal(browser, add, party.id, ["track", "booking"])
  try {
    await guest.setViewportSize({ width: 375, height: 812 })
    await link(guest, "我的订舱").click()
    await link(guest, "提交订舱委托").click()
    await fill(guest, {
      instructions:
        "空运出口 PVG - FRA\n普货 1 x LOOSE\n品名：展示样品\n件数：15\n毛重：120 kg\n体积：1.2 CBM",
    })
    await button(guest, "提取并填入空白项").click()
    await expect(field(guest, "origin")).toHaveValue("CNPVG")
    await expect(field(guest, "mode")).toHaveValue("air")
    await expect(field(guest, "equipment")).toHaveValue("LOOSE")
    await fill(guest, { reference: "BOOK-" + id, ready_on: day(1), deliver_by: day(8), weight: "125" })
    await fit(guest)
    await button(guest, "核对委托").click()
    await expect(guest.locator(".cb-summary")).toContainText("125")
    await button(guest, "确认提交委托").click()
    await expect(guest.locator(".cm-result")).toHaveText("待受理")
    const ref = guest.url().split("/").pop()
    await p.goto("/work/client-bookings/" + ref)
    await expect(p.locator(".work-board")).toContainText("BOOK-" + id)
    await expect(p.locator(".work-board")).toContainText("提取值")
    await open(p, "退回补正", { answer: "请确认装箱后毛重" })
    await save(p)
    await button(guest, "刷新").click()
    await expect(guest.locator(".cb-response")).toContainText("请确认装箱后毛重")
    await button(guest, "补正委托").click()
    await fill(guest, { weight: "130", instructions: "装箱复核 毛重：130 kg" })
    await button(guest, "核对委托").click()
    await button(guest, "确认提交委托").click()
    await expect(guest.locator(".cm-result")).toHaveText("待受理")
    await expect(guest.locator(".cb-record h2")).toHaveCount(2)
    await p.reload()
    await open(p, "受理并建单", { answer: "收到实际毛重，已受理", evidence: "PRIVATE FILTER" })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已受理")
    await button(guest, "刷新").click()
    await expect(guest.locator("main")).toContainText("收到实际毛重")
    await expect(guest.locator("main")).not.toContainText("PRIVATE FILTER")
    await fit(guest)
    const jobLink = p.locator('.work-board a[href^="/shipments/"]').first()
    const path = (await jobLink.getAttribute("href"))!
    await jobLink.click()
    await expect(p.locator(".client-commitment")).toContainText(day(8))
    await open(p, "核对来源", { date: day(9), evidence: "PRIVATE LATER REQUEST" })
    await expect(dialog(p).locator(".term-basis a")).toHaveAttribute(
      "href",
      "/work/client-bookings/" + ref,
    )
    await expect(dialog(p).locator(".term-basis a")).toContainText("v2")
    await expect(dialog(p).locator(".term-preview")).toContainText(day(8))
    await save(p, "保存要求")
    await expect(p.locator(".client-commitment")).toContainText(day(8))
    await button(guest, "刷新").click()
    await expect(guest.locator("main")).not.toContainText("PRIVATE LATER REQUEST")
    const job = await currentRecord(p, path)
    expect(job.stage).toBe("draft")
    expect(job.weight).toBe("130.000")
    const master = await add("consols", {
      mode: "air",
      direction: "export",
      origin: "CNPVG",
      destination: "DEFRA",
      vessel: "A320",
      voyage: "SK852",
      carrier: "Sky",
      mbl: "X" + id,
      etd: day(2),
      eta: day(3),
    })
    const s = await (await p.request.get("/api/session/")).json()
    const response = await p.request.patch("/api" + path + "/", {
      headers: {
        "X-CSRFToken": s.csrf,
        "X-Workspace": String(s.workspaces[0].id),
        "If-Match": String(job.version),
      },
      data: { consol: master.id, booking: "C-" + id, hbl: "HAWB-" + id },
    })
    expect(response.ok(), (await response.text()).slice(0, 150)).toBeTruthy()
    const confirmed = await response.json()
    await add(
      path.slice(1) + "/advance",
      { stage: "booked", occurred_on: day(), evidence: "Airline receipt" },
      confirmed.version,
    )
    await button(guest, "刷新").click()
    await guest.locator('main a[href^="/client/jobs/"]').click()
    await expect(guest.locator("main")).toContainText(job.number)
    await fit(guest)
  } finally {
    await guest.close()
  }
})

test("an accepted portal offer converts on the booking desk with no duplicate charge path", async ({
  page: p,
  add,
  browser,
}) => {
  const id = unique(),
    party = await add("customers", { name: "Cloud Art " + id })
  const guest = await portal(browser, add, party.id, ["quotes", "booking"])
  try {
    const q = await add("quotes", {
      mode: "ocean",
      direction: "export",
      origin: "CNSHA",
      destination: "DEHAM",
      equipment: "40HQ",
      quantity: 1,
      goods: "Furnishings",
      category: "general",
      carrier: "Group Sea",
      customer: party.id,
      currency: "USD",
      buy: "2300",
      sell: "2800",
      ready_on: day(3),
      valid_until: day(6),
    })
    await p.goto("/quotes/" + q.id)
    await open(p, "批准报价")
    await save(p)
    await open(p, "发布到客户门户", { evidence: "Simple export" })
    await save(p, "确认发布")
    await link(guest, "我的报价").click()
    await guest.locator(".cm-entry", { hasText: q.number }).click()
    await open(guest, "接受报价", { note: "PO issued" })
    await save(guest, "接受报价")
    await link(guest, "按此报价订舱").click()
    await expect(field(guest, "origin")).toBeEditable({ editable: false })
    await fill(guest, { reference: "OCEAN-" + id, weight: "4000", volume: "55", packages: "40" })
    await button(guest, "核对委托").click()
    await button(guest, "确认提交委托").click()
    await expect(guest.locator(".cm-result")).toHaveText("待受理")
    await p.reload()
    await expect(button(p, "确认成交并转单")).toHaveCount(0)
    await p.getByRole("link", { name: /查看订舱委托/ }).click()
    await open(p, "核实报价并转单", { answer: "QUOTE ACCEPTED", evidence: "Reviewed by pricing" })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已受理")
    await button(guest, "刷新").click()
    await expect(guest.locator("main")).toContainText("QUOTE ACCEPTED")
    await p.locator('.work-board a[href^="/shipments/"]').first().click()
    await expect(p.locator("main")).toContainText("OCEAN-" + id)
    await button(p, "费用").click()
    await expect(p.locator("main")).toContainText("2,800")
    await expect(p.locator("main")).toContainText("2,300")
  } finally {
    await guest.close()
  }
})
