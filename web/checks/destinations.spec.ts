// SPDX-FileCopyrightText: 2026 yangbobo2021
import { appendFileSync } from "node:fs"
import { expect, type Page } from "@playwright/test"
import {
  button,
  colleague,
  currentRecord,
  dialog,
  link,
  peerAccess,
  test,
  unique,
} from "../tests/support"
import { direct } from "../tests/air-direct"
import { day } from "../src/labels"
import type { Place } from "../src/destinations"

async function visit(p: Page, entry: Place) {
  const failures: string[] = []
  const responses: string[] = []
  const record = (error: Error) => failures.push(error.message.slice(0, 550))
  p.on("pageerror", record)
  const observed = (r: import("@playwright/test").Response) => {
    const path = new URL(r.url()).pathname
    if (!path.startsWith("/api/")) return
    responses.push(path)
    if (!r.ok() && r.status() !== 304) failures.push(path + " " + r.status())
  }
  p.on("response", observed)
  const result = { key: entry.key, path: entry.path, heading: "", failures, responses }
  try {
    const [status, overview] = await Promise.all([
      p.goto(entry.path),
      p.waitForResponse((r) => new URL(r.url()).pathname === "/api/overview/", { timeout: 30000 }),
    ])
    expect(overview.ok()).toBe(true)
    expect(status?.ok()).toBe(true)
    const main = p.locator("main")
    await expect(main).toBeVisible()
    await expect(main).toContainText(/\S/)
    await expect(main.locator('.status-box[role="status"]')).toHaveCount(0, { timeout: 20000 })
    const requested = new URL(entry.path, p.url())
    const actual = new URL(p.url())
    expect(actual.pathname).toBe(requested.pathname)
    for (const [key, value] of requested.searchParams)
      expect(actual.searchParams.get(key), key).toBe(value)
    if (entry.key.startsWith("work.")) {
      await expect(main.locator(".work-board h1")).toContainText(entry.name[0])
    }
    for (const [key, label] of [
      ["kind", "业务对象"],
      ["stage", "询价阶段"],
      ["report", "选择报表"],
      ["metric", "分析指标"],
    ]) {
      const value = requested.searchParams.get(key)
      if (value) await expect(main.locator('select[aria-label="' + label + '"]')).toHaveValue(value)
    }
    if (entry.key.startsWith("ownership.")) {
      const active = requested.searchParams.has("scope")
        ? '.ow-scopes [aria-pressed="true"]'
        : '.ow-tabs [aria-current="page"]'
      await expect(main.locator(active)).toContainText(entry.name[0])
    }
    if (entry.key === "bill-runs.history") await expect(main.locator("h1")).toHaveText(entry.name[0])
    result.heading = (
      (await main.locator("h1").allTextContents()).join(" · ") || (await main.innerText())
    ).slice(0, 90)
    expect(result.heading.trim().length).toBeGreaterThan(0)
    await expect(main.getByRole("button", { name: "重试", exact: true })).toHaveCount(0)
  } catch (error) {
    record(error as Error)
  } finally {
    p.off("pageerror", record)
    p.off("response", observed)
  }
  return result
}

test("render every authorised destination with its actual API and declared parameters", async ({
  page,
  add,
}, info) => {
  expect(add).toBeDefined()
  const profile = await (await page.request.get("/api/session/")).json()
  const office = profile.workspaces[0]
  expect(office.role).toBe("admin")
  const result = await page.request.get("/api/views/destinations/", {
    headers: { "X-Workspace": String(office.id) },
  })
  expect(result.ok()).toBe(true)
  const places: Place[] = await result.json()
  expect(places.some((v) => v.key === "rfqs")).toBe(true)
  const queue = places.filter(
    (v) => !process.env.PORTFOLD_CENSUS_PREFIX || v.key.startsWith(process.env.PORTFOLD_CENSUS_PREFIX),
  )
  expect(queue.length).toBeGreaterThan(0)
  const total = queue.length
  const file = info.outputPath("views.jsonl")
  const broken: string[] = []
  let n = 0
  async function run(p: Page) {
    let v
    while ((v = queue.shift())) {
      const record = await visit(p, v)
      appendFileSync(file, JSON.stringify(record) + "\n")
      n++
      if (record.failures.length) {
        broken.push(v.key)
        console.error(
          v.key,
          record.failures.map((r) => r.split("\n")[0]),
        )
      }
      if (n % 50 === 0 || n === total) console.log(n + "/" + total, "visited", broken.length, "failed")
    }
  }
  await Promise.all([run(page), run(await page.context().newPage())])
  expect(n).toBe(total)
  expect(broken).toEqual([])
})

// Non-admin entry point and record-bound workspaces must not be tested
// by substituting an invented record id or bypassing the user's office choice.
test("open a role-specific report and all record-bound destinations", async ({
  browser,
  page,
  add,
}, info) => {
  const file = info.outputPath("views.jsonl")
  async function check(p: Page, key: string, path: string, role = "admin") {
    const observed = await visit(p, { key, path, name: ["", ""], kind: ["", ""] })
    appendFileSync(file, JSON.stringify({ ...observed, role }) + "\n")
    expect(observed.failures, key).toEqual([])
  }
  const peer = await colleague(browser, add, "viewer")
  try {
    const places: Place[] = await currentRecord(peer, "/views/destinations")
    const home = places.find((v) => v.key === "performance")!
    expect(home.path).toBe("/performance")
    await check(peer, home.key, home.path, "viewer")
  } finally {
    await peer.context().close()
  }

  async function selected(key: string, kind: string, id: number, base: string) {
    const change = (await add("views/adjust", {
      view: { selected: [{ kind, id }] },
      operations: [{ op: "open", view: key }],
    })) as unknown as { view: { destination: string; route: string } }
    expect(change.view).toMatchObject({
      destination: key,
      route: base + "/" + id,
      selected: [{ kind, id, version: expect.any(Number) }],
    })
    await check(page, key, change.view.route)
  }
  const { file: master, customer } = await direct(add, "791", 4)
  await selected("air-charges", "air-files", master.id, "/air-charges")
  await selected("client-access", "customers", customer.id, "/client-access")
  const plan = await add("briefs", {
    customer: customer.id,
    text: "空运出口 PVG 至 FRA 普货 1 x LOOSE，品名展示架，毛重100 kg，12件，体积0.18 CBM",
    as_enquiry: true,
  })
  await selected("brief", "briefs", plan.id, "/studio")
  const flight = await add("work/flights/0/new", {
    code: "PN311",
    origin: "PVG",
    destination: "FRA",
    aircraft: "A330",
    carrier: "Pine Air",
    reference: "Scheduled service",
    cutoff: day(3) + "T12:00:00Z",
    depart: day(4) + "T14:00:00Z",
    arrive: day(5) + "T02:00:00Z",
    pieces: 10,
    volume: 6,
    weight: 1000,
  })
  await selected("flight-recovery", "flights", flight.id, "/flight-recovery")
  const token = unique()
  const lane = { origin: "CNSHA", destination: "DEHAM" }
  const vessel = await add("consols", {
    ...lane,
    voyage: token,
    carrier: "Deepwater",
    vessel: "Brook",
    etd: day(4),
    eta: day(20),
    mbl: "M-" + token,
  })
  const job = await add("shipments", {
    ...lane,
    quantity: 1,
    equipment: "20GP",
    customer: customer.id,
    goods: "Parts",
    packages: 4,
    weight: "200",
    volume: 4,
    hbl: "H-" + token,
    shipper: "Plant",
    consignee: "Buyer",
    ready_on: day(-3),
  })
  const booking = await add("work/ocean-bookings/0/new", {
    consol: vessel.id,
    service_ref: "B-" + token,
    service: "fcl",
    equipment: "20GP",
    max_weight: "1000",
    max_volume: "20",
    shipper: "Plant",
    consignee: "Buyer",
    terms: "Order",
  })
  const base = booking.link.slice(1)
  const assigned = await add(
    base + "/attach",
    {
      items: [{ shipment: job.id }],
      evidence: "Space reserved",
    },
    booking.version,
  )
  await add(
    base + "/request",
    {
      at: day(-2) + "T06:00:00+08:00",
      via: "exchange",
      evidence: "EDI receipt",
    },
    assigned.version,
  )
  await selected("booking-review", "ocean-bookings", booking.id, "/booking-review")

  const home = (await currentRecord(page, "/offices")).current
  const name = "West " + token
  const code = "LAX" + token
  const office = await add(
    "offices",
    {
      action: "branch",
      code,
      name,
      country: "US",
      time_zone: "America/Los_Angeles",
      base_currency: home.base_currency,
    },
    home.version,
  )
  const local = await peerAccess(page, office.id)
  const party = await local("customers", { name: "Pacific " + token })
  const sample = await local("shipments", {
    customer: party.id,
    origin: "CNPVG",
    destination: "USLAX",
    mode: "air",
    quantity: 1,
    equipment: "LOOSE",
    weight: "60",
    packages: 2,
  })
  await page.goto("/analytics")
  await link(page, "分支对照").click()
  const label = code + " · " + name
  await page.getByRole("checkbox", { name: label }).check()
  await button(page, "查看对照").click()
  await button(page, label + " · 核对本期").click()
  await expect(dialog(page)).toContainText("America/Los_Angeles")
  await button(dialog(page), "切换并核对").click()
  await expect(page.locator(".mt-records")).toContainText(sample.number)
  const reached = new URL(page.url())
  expect(reached.pathname).toBe("/analytics/office/" + office.id)
  await check(page, "office", reached.pathname + reached.search)
  await expect(page.locator(".mt-records")).toContainText(sample.number)
})
