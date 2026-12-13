// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  open,
  save,
  field,
  button,
  lookup,
  fit,
  unique,
  colleague,
  peerAccess,
  fill,
} from "./support"
import { portal } from "./client"
import { link } from "./support"
import { day } from "../src/labels"

test("client uses released tariff with live estimates and old visibility ends on withdrawal", async ({
  add,
  browser,
  page: p,
}) => {
  const code = unique()
  const customer = await add("customers", { name: "Harbor " + code })
  const peer = await colleague(browser, add, "manager")
  const guest = await portal(browser, add, customer.id, ["quotes"])
  try {
    const calendars = await Promise.all(
      ["CN", "DE"].map((country) =>
        add("work/calendars/0/new", {
          code: country + code,
          name: country + code,
          country,
          zone: country === "CN" ? "Asia/Shanghai" : "Europe/Berlin",
          weekdays: "1234567",
          evidence: "Working days",
        }),
      ),
    )
    const pool = await add("work/allotments/0/new", {
      reference: "Transit " + code,
      carrier: "Transit " + code,
      origin: "CNSHA",
      equipment: "LCL",
      start: day(-2),
      end: day(50),
      total: 12,
      measure: "unit",
      segments: [{ service: "Line", calendar: calendars[0].id, destination: "DEHAM", transit: 7 }],
      delivery: calendars[1].id,
      evidence: "Terms signed",
    })
    const quota = await add(
      pool.link.slice(1) + "/allocate",
      { customer: customer.id, ceiling: 10, evidence: "Customer terms" },
      pool.version,
    )
    const rate = await add(
      quota.link.slice(1) + "/tariff",
      {
        currency: "USD",
        basis: "unit",
        buy: 712,
        sell: 850,
        extras: [{ item: "Origin fee", buy: 10, party: "Private supplier", sell: 12, basis: "job" }],
        evidence: "Price sheet",
      },
      quota.version,
    )
    await (
      await peerAccess(peer)
    )(quota.link.slice(1) + "/review", { decision: "approve", evidence: "Approved price" }, rate.version)
    await p.goto(quota.link)
    await open(p, "开放专属价", {
      until: day(14),
      terms: "Port to port only",
      evidence: "Verified contact",
    })
    await lookup(p, "contact", "Vida")
    await save(p)
    await guest.goto("/client/prices")
    await guest.locator(".cp-entry").click()
    await expect(guest.locator("main")).toContainText("Port to port only")
    await expect(guest.locator("main")).not.toContainText("Private supplier")
    await expect(guest.locator("main")).not.toContainText("712")
    await fill(guest, { ready: day(1), deadline: day(20), quantity: "2" })
    await button(guest, "试算费用").click()
    await expect(guest.locator(".cp-balance")).toContainText("1,712.00")
    await expect(guest.locator(".cp-result")).toContainText(day(8))
    await guest.setViewportSize({ width: 375, height: 760 })
    await fit(guest)
    await field(guest, "quantity").fill("1")
    await expect(guest.locator(".cp-result")).toHaveCount(0)
    await button(guest, "试算费用").click()
    await expect(guest.locator(".cp-balance")).toContainText("862.00")
    await link(guest, "按此价询价").click()
    await expect(field(guest, "body")).toHaveValue(/1 x LCL/)
    await button(guest, "核对本次资料").click()
    await expect(guest.locator(".ci-preview")).toContainText("DEHAM")
    await button(guest, "提交询价").click()
    await expect(guest.locator(".cm-result")).toHaveText("已提交")
    await open(p, "收回查价权限", { evidence: "Withdrawn" })
    await lookup(p, "grant", "Vida")
    await save(p)
    await guest.goto("/client/prices")
    await expect(guest.locator("main")).toContainText("没有匹配的生效价表")
  } finally {
    await guest.close()
    await peer.close()
  }
})
