// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, button, open, save, fit, currentRecord, unique, dialog } from "./support"
import { day } from "../src/labels"

test("Review a new air rate, recalculate and continue from a confirmed quote to a verified job plan", async ({
  page: p,
  add,
}) => {
  const client = await add("customers", { name: "航空新运价 " + unique() })
  const lane = {
    mode: "air",
    direction: "export",
    origin: "CNPVG",
    destination: "ATVIE",
    equipment: "LOOSE",
    category: "general",
  }
  const mail = await add("inbox", {
    subject: "Vienna air " + unique(),
    body: "Please compare the rates",
  })
  await add(
    "inbox/" + mail.id + "/review",
    {
      customer: client.id,
      fields: {
        ...lane,
        quantity: "1",
        packages: "10",
        goods: "时装",
        weight: "88",
        volume: "0.5",
        deliver_by: day(5),
      },
    },
    mail.version,
  )
  const base = {
    ...lane,
    carrier: "Air " + unique(),
    buy: "2.15",
    sell: "3.50",
    currency: "USD",
    basis: "chargeable",
    increment: "0.5",
    transit_days: 3,
    valid_from: day(),
    valid_until: day(20),
  }
  await add("rates", base)
  const old = await add("briefs", { source: mail.id, strategy: "cost" })
  const path = "/studio/" + old.id
  await p.goto(path)
  const pane = p.locator(".change-check")
  await expect(pane).toContainText("依据已核验")
  const newRate = await add("rates", {
    ...base,
    buy: "1.23",
    sell: "2.60",
    carrier: "Danube " + unique(),
  })
  await button(pane, "重新核验").click()
  await expect(pane).toContainText("原方案已失效")
  await expect(pane.locator(".change-fact").filter({ hasText: newRate.number })).toContainText("Danube")
  await expect(button(p, "生成待审报价")).toHaveCount(0)
  await open(p, "按最新依据重算", { reason: "核实最新有效的空运报价" })
  await save(p, "按最新依据重算")
  await expect(p).not.toHaveURL(path)
  await button(p, "生成待审报价").click()
  await save(p)
  await expect(p.locator(".plan-state")).toHaveText("已执行")
  const confirmed = new URL(p.url()).pathname
  const id = confirmed.split("/").pop()
  const quote = "quotes/" + (await currentRecord(p, "/briefs/" + id)).quote
  const signed = await add(quote + "/review", { decision: "approved" }, 1)
  const job = await add(quote + "/accept", { evidence: "Confirmed by customer" }, signed.version)
  await p.setViewportSize({ width: 375, height: 812 })
  await p.reload()
  await expect(pane).toContainText(job.number)
  await pane.locator("summary").click()
  await expect(pane.locator(".change-fact").filter({ hasText: "到达与承诺" })).toContainText(day(5))
  await fit(p)
  await open(p, "准备后续方案", { reason: "核实成交交期后准备订舱" })
  await save(p, "准备后续方案")
  await expect(p).not.toHaveURL(confirmed)
  await expect(p.locator(".plan-mark")).toContainText("运输跟进")
  await expect(button(p, "建立跟进任务")).toBeVisible()
  await p.getByRole("link", { name: "查看原方案" }).click()
  await expect(p).toHaveURL(confirmed)
  await expect(p.locator(".plan-state")).toHaveText("已执行")
  await expect(p.getByRole("link", { name: "查看后续方案" })).toBeVisible()
  await expect(button(p, "准备后续方案")).toHaveCount(0)
  await fit(p)
})

test("Inspect a revised sailing, trace the customer notice and retain the original estimates", async ({
  page: p,
  add,
}) => {
  const id = unique()
  const customer = await add("customers", { name: "Atlantic " + id, email: "office@example.org" })
  const lane = { origin: "CNSHA", destination: "DEHAM", direction: "export" }
  const master = await add("consols", {
    ...lane,
    mbl: "MS" + id,
    carrier: "Shipping Co",
    voyage: id,
    vessel: "Mira",
    etd: day(2),
    eta: day(19),
  })
  const j = await add("shipments", {
    ...lane,
    hbl: "HB" + id,
    consol: master.id,
    booking: "BK" + id,
    customer: customer.id,
    goods: "Textiles",
    equipment: "LCL",
    quantity: 1,
    packages: 9,
    weight: 140,
    ready_on: day(-1),
  })
  await add(
    "shipments/" + j.id + "/advance",
    { stage: "booked", occurred_on: day(), evidence: "Confirmation" },
    j.version,
  )
  const plan = await add("briefs", { shipment: j.id })
  const change = {
    consol: master.id,
    notice: "MBL: MS" + id + "\nRevised ETA: " + day(22) + "\nInternal note",
  }
  const preview = (await add("schedule/preview", change, master.version)) as unknown as {
    signature: string
  }
  await add("schedule", { ...change, signature: preview.signature }, master.version)
  await p.goto("/studio/" + plan.id)
  const pane = p.locator(".change-check")
  await expect(pane).toContainText("原方案已失效")
  const masterRow = pane.locator(".change-fact").filter({ hasText: master.number })
  await expect(masterRow.locator("s")).toContainText(day(19))
  await expect(masterRow).toContainText(day(22))
  await expect(pane).toContainText("客户或代理通知")
  await button(pane, "拟写通知").click()
  await button(dialog(p), "查看方案").click()
  await expect(p.locator(".work-choice").first()).toContainText(day(22))
  await expect(p.locator(".work-choice").first()).not.toContainText("Internal note")
  await fit(p)
})
