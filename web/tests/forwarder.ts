// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Browser, type Page } from "@playwright/test"
import { randomUUID, createHash } from "node:crypto"
import { readFile } from "node:fs/promises"
import {
  button,
  colleague,
  currentRecord,
  dialog,
  field,
  fixtureProvider,
  fit,
  open,
  peerAccess,
  save,
  unique,
  type Add,
} from "./support"

export type Mode = "air" | "ocean"
export type Direction = "export" | "import"
export type Entry = { id: number; number: string; version: number }
export type Work = { link: string; id: number; number: string }
export type Job = Entry & {
  packages: number
  direction: Direction
  mode: Mode
  customer: number
  stage: string
  hbl: string
}
type Plan = Entry & {
  quote: number
  brief: { offers: { carrier: string; buy: string; sell: string }[] }
}
type Endpoint = { link: string }
type Result = { preview: { options: { values: Record<string, unknown>; title: string[] }[] } }
const uuid = () => randomUUID()
export const fingerprint = (content: Buffer) => createHash("sha256").update(content).digest("hex")
export const mail = (
  subject: string,
  from: string,
  body: string,
  filename: string,
  attachment: Buffer,
) =>
  Buffer.from(
    [
      "From: " + from,
      "Subject: " + subject,
      "MIME-Version: 1.0",
      'Content-Type: multipart/mixed; boundary="operation"',
      "",
      "--operation",
      "Content-Type: text/plain; charset=utf-8",
      "",
      body,
      "--operation",
      "Content-Type: text/plain; charset=utf-8",
      'Content-Disposition: attachment; filename="' + filename + '"',
      "Content-Transfer-Encoding: base64",
      "",
      attachment.toString("base64"),
      "--operation--",
      "",
    ].join("\r\n"),
  )

export class Seat {
  constructor(
    readonly page: Page,
    readonly office: number,
    readonly csrf: string,
  ) {}
  static async create(browser: Browser, add: Add, id: number, role: string) {
    const page = await colleague(browser, add, role)
    const session = await (await page.request.get("/api/session/")).json()
    expect(session.workspaces.map((r: Entry) => r.id)).toEqual([id])
    return new Seat(page, id, session.csrf)
  }
  async read(path: string) {
    const [part, query] = path.split("?")
    const response = await this.page.request.get("/api" + part + "/" + (query ? "?" + query : ""), {
      headers: { "X-Workspace": String(this.office) },
    })
    expect(response.ok(), path + " " + response.status()).toBeTruthy()
    return response.json()
  }
  async write<T = Entry>(
    path: string,
    data: object,
    version?: number,
    options: { key?: string; status?: number; patch?: boolean } = {},
  ): Promise<T> {
    const r = await this.page.request.fetch("/api" + path + "/", {
      method: options.patch ? "PATCH" : "POST",
      headers: {
        "X-Workspace": String(this.office),
        "X-CSRFToken": this.csrf,
        "Idempotency-Key": options.key || uuid(),
        ...(version ? { "If-Match": String(version) } : {}),
      },
      data,
    })
    if (options.status)
      expect(r.status(), path + " " + (await r.text()).slice(0, 360)).toBe(options.status)
    else expect(r.ok(), path + " " + (await r.text()).slice(0, 360)).toBeTruthy()
    return r.json()
  }
  async act<T = Work>(row: Endpoint, action: string, data: object = {}, status?: number) {
    const current = await this.read(row.link)
    return this.write<T>(row.link + "/" + action, data, current.version, { status })
  }
  async option(row: Endpoint, action: string, data: object = {}) {
    const result = await this.act<Result>(row, action, data)
    expect(result.preview.options[0]?.values, action).toBeTruthy()
    return result.preview.options[0].values
  }
  async confirm<T = Entry>(action: string, args: object, row?: Entry) {
    const plan = await this.write<{ uid: string; fingerprint: string; impact: unknown[] }>(
      "/actions/preview",
      {
        channel: "human",
        action,
        arguments: args,
        purpose: "Matched the source and authorization",
        ...(row ? { target: row.id, version: row.version } : {}),
      },
    )
    expect(plan.impact.length).toBeGreaterThan(0)
    const run = () =>
      this.write<{ result: T; operation: string; status: string }>("/actions/" + plan.uid, {
        fingerprint: plan.fingerprint,
        confirm: true,
      })
    const applied = await run()
    expect(applied.status).toBe("executed")
    expect(await run()).toEqual(applied)
    return applied.result
  }
}

export async function staff(browser: Browser, p: Page, add: Add, mode: Mode, direction: Direction) {
  const inbound = direction === "import",
    air = mode === "air"
  const prefix = mode + "-" + direction,
    tag = unique()
  const root = await currentRecord(p, "/offices")
  const time_zone = inbound ? "Europe/Berlin" : "Asia/Shanghai"
  const currency = inbound ? "EUR" : "USD"
  const office = await add(
    "offices",
    {
      action: "company",
      name: (inbound ? "易港德国 " : "远合上海 ") + tag,
      code: "FO" + tag,
      country: inbound ? "DE" : "CN",
      time_zone,
      base_currency: currency,
    },
    root.current.version,
  )
  const admin = await peerAccess(p, office.id)
  await admin("team", { action: "ai", active: true, provider: fixtureProvider })
  const seats: Seat[] = []
  const errors: string[] = []
  async function seat(role: string) {
    const user = await Seat.create(browser, admin, office.id, role)
    user.page.on("pageerror", (e) => errors.push(role + ": " + e.message))
    user.page.on("response", (r) => {
      if (r.status() >= 500 && !(inbound && r.status() === 502 && r.url().endsWith("/api/assist/")))
        errors.push(role + " " + r.status() + " " + r.url())
    })
    seats.push(user)
    return user
  }
  const pricing = await seat("pricing"),
    manager = await seat("manager"),
    ops = await seat("ops")
  const lane = { mode, direction, origin: air ? "CNPVG" : "CNSHA", destination: air ? "DEFRA" : "DEHAM" }
  const pieces = air ? 12 : 5,
    weight = air ? "120" : "250",
    volume = air ? "1.2" : "5"
  const carrier = air ? "Pine Air" : "Test Line",
    goods = air ? "Books" : "Lamps"
  const equipment = air ? "LOOSE" : "LCL"
  const buy = air ? "400.00" : "500.00",
    sell = air ? "600.00" : "800.00"
  const day = (delta = 0) =>
    new Intl.DateTimeFormat("sv-SE", { timeZone: time_zone }).format(
      new Date(Date.now() + delta * 86400000),
    )
  const at = (d: number, h: number) => day(d) + "T" + String(h).padStart(2, "0") + ":00:00Z"
  async function capture(page: Page, stage: string) {
    if (process.env.PORTFOLD_ACCEPTANCE_IMAGES === "1") {
      await expect(page.locator(".toast:not(.bad)")).not.toBeVisible()
      await page.screenshot({
        path: "../.local/companion-" + prefix + "-" + stage + ".png",
        animations: "disabled",
      })
    }
  }
  async function done() {
    await Promise.all(seats.map((s) => s.page.close()))
    expect(errors).toEqual([])
  }
  return {
    pricing,
    manager,
    ops,
    office,
    admin,
    seat,
    done,
    tag,
    air,
    inbound,
    lane,
    day,
    at,
    currency,
    pieces,
    weight,
    volume,
    carrier,
    goods,
    equipment,
    buy,
    sell,
    capture,
  }
}
export type Staff = Awaited<ReturnType<typeof staff>>

export async function intake(f: Staff) {
  const {
    pricing,
    manager,
    ops,
    tag,
    air,
    inbound,
    lane,
    day,
    currency,
    pieces,
    weight,
    volume,
    carrier,
    goods,
    equipment,
    buy,
    sell,
    capture,
  } = f
  const sender = "buyer-" + tag.toLowerCase() + "@example.org"
  const party = "Mirasol " + tag
  const customer = await pricing.write("/customers", {
    name: party,
    email: sender,
    country: "DE",
    terms_days: 30,
  })
  const rates = []
  for (const [provider, price] of [
    [carrier, air ? "2" : "100"],
    ["Pacific Cargo", air ? "2.5" : "110"],
  ]) {
    rates.push(
      await pricing.write("/rates", {
        ...lane,
        equipment,
        carrier: provider,
        basis: air ? "chargeable" : "wm",
        increment: air ? "0.5" : "0.1",
        category: "general",
        currency,
        buy: price,
        sell: air ? "3" : "160",
        valid_from: day(-40),
        valid_until: day(32),
        transit_days: air ? 2 : 15,
      }),
    )
  }
  const list = Buffer.from(
    "Packages: " + pieces + "\nGross weight: " + weight + " kg\nVolume: " + volume + " CBM\n",
  )
  const original = mail(
    "RFQ " +
      (air ? "Air" : "Ocean") +
      " freight " +
      lane.direction +
      " " +
      (air ? "PVG-FRA" : "CNSHA to DEHAM"),
    sender,
    [
      "Please quote this shipment",
      "General cargo 1 x " + equipment,
      "Goods: " + goods,
      "Packages: " + (pieces - 1),
      "Shipper: Ship",
      "Consignee: Luce",
      "Incoterm: DDP",
      "Deliver by " + day(air ? 3 : 17),
      "Portfold journey " + lane.direction + " " + tag,
    ].join("\r\n"),
    "packing.txt",
    list,
  )
  const p = pricing.page
  await p.goto("/inbox")
  await open(p, "导入委托")
  await button(p, "导入 .eml").click()
  await field(dialog(p), "file").setInputFiles({
    name: "request.eml",
    mimeType: "message/rfc822",
    buffer: original,
  })
  await save(p, "保存")
  await p.waitForURL(/\/inbox\/\d+$/)
  const path = new URL(p.url()).pathname
  const incoming = await pricing.read(path)
  expect(incoming.conflicts).toEqual(["packages"])
  expect(incoming.attachments[0].checksum).toBe(fingerprint(list))
  const download = p.waitForEvent("download")
  await button(p.locator(".heading"), "下载原件").click()
  expect(await readFile(await (await download).path())).toEqual(original)
  await p.locator(".suggestions button").filter({ hasText: party }).click()
  const ai = p.waitForResponse((r) => r.url().endsWith("/api/assist/"))
  await button(p, "请求 AI 提取").click()
  expect((await ai).status()).toBe(inbound ? 502 : 200)
  if (inbound) await expect(p.getByRole("alert")).toContainText("等待模型答复超时")
  else await expect(p.locator(".reading-model")).toContainText("99")
  await button(p, "确认复核").click()
  await expect(p.getByRole("alert").filter({ hasText: "逐项核实" })).toBeVisible()
  const source = p.locator(".review-conflicts")
  await source.getByRole("button", { name: new RegExp("^packing\\.txt · " + pieces + "\\s") }).click()
  await expect(field(p, "packages")).toHaveValue(String(pieces))
  await expect(field(p, "weight")).toHaveValue(weight)
  await field(p, "packages").scrollIntoViewIfNeeded()
  await capture(p, "correct")
  await button(p, "确认复核").click()
  await expect(button(p, "创建报价")).toBeEnabled()
  const checked = await pricing.read(path)
  expect(checked).toMatchObject({
    customer: customer.id,
    state: "reviewed",
    fields: { packages: String(pieces), weight },
  })
  const plan = await pricing.write<Plan>("/briefs", {
    source: incoming.id,
    customer: customer.id,
    strategy: "cost",
  })
  expect(plan.brief.offers.map((o) => o.carrier)).toEqual([carrier, "Pacific Cargo"])
  expect(plan.brief.offers[0]).toMatchObject({ buy, sell })
  await p.goto("/studio/" + plan.id)
  await expect(p.locator(".offer-option")).toHaveCount(2)
  await expect(p.locator(".offer-option.picked")).toContainText(rates[0].number)
  await p.locator(".offer-option").first().scrollIntoViewIfNeeded()
  await capture(p, "offers")
  await open(p, "生成待审报价")
  await expect(dialog(p)).toContainText(currency + " " + sell)
  await save(p)
  await expect(p.locator(".plan-state")).toHaveText("已执行")
  const adopted = await pricing.read("/briefs/" + plan.id)
  const quotePath = "/quotes/" + adopted.quote
  const lead = manager.page
  await lead.setViewportSize({ width: 390, height: 844 })
  await lead.goto(quotePath)
  await open(lead, "批准报价", { note: "Confirmed weight, currency and customer instructions" })
  await fit(lead)
  await capture(lead, "quote-phone")
  await save(lead)
  await expect(lead.locator("h1 .badge")).toHaveText("已批准")
  const q = await pricing.read(quotePath)
  await pricing.write(
    quotePath + "/issue",
    {
      channel: "email",
      recipient: "Buyer",
      event_on: day(),
      follow_on: day(1),
      digest: q.exchange.digest,
      evidence: "Signed quotation copy on file",
    },
    q.version,
  )
  const release = await pricing.read(quotePath)
  const created = await pricing.confirm<Job>(
    "quotes.accept",
    { evidence: "Signed order " + tag },
    release,
  )
  const url = "/shipments/" + created.id
  const job: Job = await ops.read(url)
  expect(job).toMatchObject({
    packages: pieces,
    direction: lane.direction,
    mode: lane.mode,
    customer: customer.id,
    stage: "draft",
  })
  const originals = await ops.read("/evidence" + url + "/chain?section=documents")
  const attached = originals.results.find((r: { kind: string }) => r.kind === "documents")
  expect(attached).toBeTruthy()
  const doc = await ops.read("/documents/" + attached.id)
  expect(doc.checksum).toBe(fingerprint(list))
  await ops.confirm(
    "documents.review",
    { fields: {}, note: "Verified the packing list against the customer order" },
    doc,
  )
  await lead.setViewportSize({ width: 1440, height: 960 })
  return {
    ...f,
    job,
    url,
    plan,
    customer,
    party,
    original,
    list,
    mail: incoming.id,
    quote: adopted.quote,
    doc: attached.id,
  }
}
export type File = Awaited<ReturnType<typeof intake>>
