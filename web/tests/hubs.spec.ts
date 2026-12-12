// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { test, open, fill, save, fit, lookup, unique, button, dialog } from "./support"

test("review onward transfers, release booked space and follow the job link", async ({
  page: p,
  add,
}) => {
  const key = unique()
  const customer = await add("customers", { name: "Connect " + key })
  const job = await add("shipments", {
    customer: customer.id,
    mode: "multimodal",
    direction: "transit",
    origin: "CNPVG",
    destination: "USJFK",
    equipment: "PALLET",
    quantity: 1,
    weight: "33",
    volume: "0.42",
    goods: "Lighting",
    packages: 9,
  })
  const station = async (place: string) =>
    await add("work/hub-stations/0/new", {
      agent: customer.id,
      place,
      name: "Terminal " + place,
      code: place + key,
      transfer: 40,
    })
  const a = await station("CNPVG"),
    b = await station("CNCAN"),
    c = await station("USJFK")
  const run = async (from: number, to: number, mode: string, time: number) =>
    await add("work/hub-runs/0/new", {
      start: from,
      end: to,
      mode,
      carrier: "Bridge",
      service: mode + key,
      capacity: 12,
      weight: "1000",
      volume: "9",
      depart: day(time) + "T08:00:00+08:00",
      arrive: day(time) + "T19:00:00+08:00",
    })
  await run(a.id, b.id, "road", 2)
  const last = await run(b.id, c.id, "air", 3)
  await p.goto("/work/hub-plans")
  await open(p, "智能选线", { ready: day(1) + "T19:00", deadline: day(4) + "T08:00" })
  await lookup(p, "shipment", job.number)
  await button(dialog(p), "查看方案").click()
  await expect(dialog(p)).toContainText("air" + key)
  await button(dialog(p), "核对方案").first().click()
  await fill(dialog(p), { evidence: "Confirmed" })
  await save(p, "保存")
  await expect(p.locator("h1 .badge")).toHaveText("已配载")
  const plan = p.url()
  await p
    .getByText("air" + key, { exact: true })
    .first()
    .click()
  await expect(p).toHaveURL(new RegExp(last.link + "$"))
  await expect(p.locator("main")).toContainText(job.number)
  await p.setViewportSize({ width: 390, height: 844 })
  await fit(p)
  await p.goto(plan)
  await expect(p.locator("h1 .badge")).toHaveText("已配载")
  await fit(p)
  await open(p, "撤销预留", { evidence: "Moved by shipper" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("作废")
  await p.getByText(job.number, { exact: true }).first().click()
  await expect(p).toHaveURL(new RegExp("/shipments/" + job.id + "$"))
})
