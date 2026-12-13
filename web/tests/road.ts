// SPDX-FileCopyrightText: 2026 yangbobo2021
import { day } from "../src/labels"
import { unique, type Add } from "./support"

export const territories = { countries: [{ country: "GB" }], categories: [{ category: "general" }] }
export const fileEvidence = { evidence: "Checked against local records" }
export const inMinutes = (minutes: number) => new Date(Date.now() + 60000 * minutes).toISOString()

export async function garage(add: Add, review: Add) {
  const id = unique()
  const fleet = await add("work/fleets/0/new", {
    code: id,
    name: "Fleet " + id,
    kind: "own",
    home: "GBLHR",
    zone: "Europe/London",
    ...fileEvidence,
  })
  const driver = await add("work/drivers/0/new", {
    fleet: fleet.id,
    code: "D" + id,
    name: "Driver " + id,
    issuer: "GB",
    identity: "FILE-" + id,
    base: "GBLHR",
    ...fileEvidence,
  })
  const asset = await add("work/road-assets/0/new", {
    fleet: fleet.id,
    code: "A" + id,
    registration: "RG" + id,
    issuer: "GB",
    base: "GBLHR",
    kind: "rigid",
    configuration: "box",
    tare: "3000",
    capacity: "7200",
    overall: "3.5",
    volume: "30",
    pallets: 10,
    length: "7",
    width: "2.3",
    height: "2.2",
    last_at: inMinutes(-4000),
    km: "50000",
    inspect_by: day(60),
    service_km: "55000",
    ...fileEvidence,
  })
  async function permit(r: typeof asset, data: object) {
    const doc = await add(
      r.link.slice(1) + "/file",
      {
        reference: unique(),
        issuer: "Authority",
        start: day(-10),
        end: day(40),
        ...territories,
        ...fileEvidence,
        ...data,
      },
      r.version++,
    )
    await review(doc.link.slice(1) + "/review", { decision: "accept", ...fileEvidence }, doc.version)
  }
  await permit(fleet, { kind: "operator" })
  await permit(fleet, { kind: "insurance" })
  await permit(driver, { types: [{ type: "rigid" }] })
  await permit(asset, {})
  return { id, fleet, driver, asset }
}
export async function roster(add: Add, review: Add) {
  const built = await garage(add, review)
  const rule = await add("work/shift-rules/0/new", {
    fleet: built.fleet.id,
    reference: "HP" + built.id,
    start: day(-15),
    end: day(50),
    countries: territories.countries,
    span: 720,
    drive: 460,
    continuous: 180,
    pause: 35,
    rest: 600,
    days: 7,
    window_span: 4000,
    window_drive: 2200,
    checks: [{ item: "Operator record" }, { item: "Release memo" }],
    ...fileEvidence,
  })
  await review(rule.link.slice(1) + "/review", { decision: "accept", ...fileEvidence }, rule.version)
  const assign = async (extra: object = {}) =>
    add("work/driver-duties/0/new", {
      rule: rule.id,
      driver: built.driver.id,
      power: built.asset.id,
      start: inMinutes(-150),
      end: inMinutes(480),
      drive: 360,
      km: 420,
      ...territories,
      ...fileEvidence,
      ...extra,
    })
  return { ...built, rule, assign }
}
export async function points(add: Add, id = unique()) {
  const site = (code: string, name: string, lat: number, lon: number, options: object = {}) =>
    add("work/road-places/0/new", {
      code: code + id,
      name: name + " " + id,
      kind: "warehouse",
      place: "GBLHR",
      zone: "Europe/London",
      address: code + " warehouse " + id,
      lat: String(lat),
      lon: String(lon),
      always: true,
      ...fileEvidence,
      ...options,
    })
  const first = await site("A", "West", 51.477, -0.45)
  const last = await site("B", "East", 51.491, -0.33)
  const customer = await add("customers", { name: "Book Club " + id })
  const order = (ref: string, extra: object = {}) =>
    add("work/road-orders/0/new", {
      customer: customer.id,
      reference: ref,
      kind: "ltl",
      purpose: "main",
      loading: first.id,
      unloading: last.id,
      ready: inMinutes(-120),
      collect_by: inMinutes(80),
      due_from: inMinutes(-60),
      due: inMinutes(270),
      load_time: 10,
      unload_time: 10,
      goods: "Books",
      packages: 4,
      weight: 320,
      volume: "1.1",
      ...fileEvidence,
      ...extra,
    })
  return { id, customer, site, first, last, order }
}
export async function routing(
  add: Add,
  review: Add,
  bind?: (driver: Awaited<ReturnType<Add>>) => Promise<void>,
) {
  const garage = await roster(add, review)
  const { id } = garage
  if (bind) await bind(garage.driver)
  const duty = await garage.assign()
  const pts = await points(add, id)
  const matrix = await add("work/road-matrices/0/new", {
    reference: "MX" + id,
    provider: "Driver route assessment",
    currency: "GBP",
    start: inMinutes(-500),
    end: inMinutes(700),
    classes: [{ kind: "rigid" }],
    categories: territories.categories,
    ...fileEvidence,
    arcs: ["A", "B"].map((code) => ({
      origin: code + id,
      destination: (code === "A" ? "B" : "A") + id,
      km: 10,
      drive: 12,
      gross: 25000,
      clearance: "4.8",
      toll: "2.50",
    })),
  })
  await review(matrix.link.slice(1) + "/review", { decision: "accept", ...fileEvidence }, matrix.version)
  const item = await pts.order("BK" + id)
  return { ...garage, ...pts, duty, matrix, item }
}
