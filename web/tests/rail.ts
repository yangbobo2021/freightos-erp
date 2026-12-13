// SPDX-FileCopyrightText: 2026 yangbobo2021
import { type Page } from "@playwright/test"
import { currentRecord, unique, type Add } from "./support"
import { day } from "../src/labels"

export const verification = { evidence: "Station duty officer checklist" }
export const afterHours = (h: number) => new Date(Date.now() + 3600000 * h).toISOString()
export const handoff = (n: number, reference: string, extra: object = {}) => ({
  at: afterHours(n),
  reference,
  counterparty: "Rail carrier",
  ...verification,
  ...extra,
})

export async function railway(add: Add, approve: Add) {
  const id = unique()
  const carrier = await add("customers", { name: "Rail " + id })
  const owner = await add("customers", { name: "Wagon leasing " + id })
  const accept = async (r: Awaited<ReturnType<Add>>) =>
    approve(r.link.slice(1) + "/review", { decision: "accept", ...verification }, r.version)
  const register = async (k: string, place: string, overrides: object = {}) => {
    const r = await add("work/rail-stations/0/new", {
      network: id,
      code: k + id,
      name: k + " Freight " + id,
      operator: carrier.id,
      place,
      address: k + " Freight Road",
      zone: "Europe/Berlin",
      transfer: 30,
      services: [
        "box",
        "full",
        "part",
        "train",
        "empty",
        "transfer",
        "border",
        "road",
        "interchange",
      ].map((service) => ({ service })),
      gauges: [{ gauge: 1435 }],
      ...verification,
      ...overrides,
    })
    await accept(r)
    return r
  }
  const start = await register("A", "DEBER"),
    end = await register("B", "DEHAM")
  const profile = {
    authority: id,
    owner: owner.id,
    scheme: "local",
    tenure: "lease",
    kind: "van",
    model: "Model Q",
    gauge: 1435,
    tare: "15000",
    payload: "42000",
    volume: 80,
    length: 17,
    shared: true,
    start: day(-120),
    end: day(70),
    inspection: day(50),
    reference: "LEASE-" + id,
    ...verification,
  }
  const wagon = async (n: string, extra: object = {}, station = start) => {
    const r = await add("work/rail-wagons/0/new", { ...profile, serial: n + id, ...extra })
    const active = await accept(r)
    return add(
      r.link.slice(1) + "/receive",
      handoff(-180, "IN-" + id, { station: station.id }),
      active.version,
    )
  }
  return { id, carrier, owner, accept, register, start, end, profile, wagon }
}

export async function schedule(
  add: Add,
  setup: Awaited<ReturnType<typeof railway>>,
  options: {
    start?: number
    route?: { id: number }[]
    ref?: string
    carrier?: number
    service?: string
    step?: number
    gauge?: number
    limits?: object
  } = {},
) {
  const { id, carrier, accept } = setup
  const {
    start = 6,
    route = [setup.start, setup.end],
    ref = "RUN-" + id,
    service = "EX" + id,
    step = 5,
  } = options
  const r = await add("work/rail-trains/0/new", {
    carrier: options.carrier ?? carrier.id,
    reference: ref,
    service,
    gauge: options.gauge ?? 1435,
    ...verification,
    calls: route.map((s, i) => ({
      station: s.id,
      start: afterHours(start + i * step),
      end: afterHours(start + i * step + 1),
      drop: i > 0,
      ...(i === route.length - 1
        ? {}
        : {
            cutoff: afterHours(start + i * step - 1),
            km: 148,
            gross: 230000,
            length: 124,
            positions: 6,
            ...options.limits,
          }),
    })),
  })
  return accept(r)
}

export async function wayJob(
  add: Add,
  setup: Awaited<ReturnType<typeof railway>>,
  extra: object = {},
  path: object = {},
) {
  const { id } = setup
  const customer = await add("customers", { name: "Rail Logistics " + id })
  const lane = { origin: "DEBER", destination: "DEHAM", mode: "rail", direction: "domestic", ...path }
  const consol = await add("consols", {
    ...lane,
    carrier: "Rail " + id,
    vessel: "Regional",
    voyage: "R" + id,
    mbl: "M" + id,
    etd: day(-5),
    eta: day(2),
  })
  const job = await add("shipments", {
    ...lane,
    customer: customer.id,
    consol: consol.id,
    hbl: "H" + id,
    booking: "B" + id,
    shipper: "Freight Buyer",
    consignee: "Freight Seller",
    equipment: "WAGON",
    quantity: 1,
    goods: "Tools",
    weight: "20000",
    volume: 10,
    packages: 30,
    ...extra,
  })
  return job
}

export async function railOrder(
  add: Add,
  setup: Awaited<ReturnType<typeof railway>>,
  job: Awaited<ReturnType<Add>>,
  extra: object = {},
) {
  return add("work/rail-orders/0/new", {
    shipment: job.id,
    operator: setup.carrier.id,
    reference: "RO-" + setup.id,
    origin: setup.start.id,
    destination: setup.end.id,
    ready: afterHours(-120),
    deadline: afterHours(40),
    ...verification,
    ...extra,
  })
}

export async function acceptedOrder(
  add: Add,
  setup: Awaited<ReturnType<typeof railway>>,
  job: Awaited<ReturnType<Add>>,
  extra: object = {},
  packing = "Case",
) {
  let order = await railOrder(add, setup, job, extra)
  const path = order.link.slice(1) + "/"
  order = await add(
    path + "lot",
    {
      mark: "LOT" + setup.id,
      items: [{ packing, packages: 30, weight: "20000", volume: 10 }],
      ...verification,
    },
    order.version,
  )
  order = await add(path + "submit", handoff(-146, "APP" + setup.id), order.version)
  return add(path + "reply", handoff(-144, "CF" + setup.id, { decision: "confirm" }), order.version)
}

export async function plannedTrain(
  add: Add,
  setup: Awaited<ReturnType<typeof railway>>,
  options: Parameters<typeof schedule>[2] = {},
  car?: Awaited<ReturnType<Add>>,
) {
  const train = await schedule(add, setup, options)
  const wagon = car ?? (await setup.wagon("WX"))
  return add(
    train.link.slice(1) + "/assign",
    { rows: [{ wagon: wagon.id, position: 1, last: options?.route?.length ?? 2 }], ...verification },
    train.version,
  )
}

export async function routeOrder(
  add: Add,
  order: Awaited<ReturnType<Add>>,
  train: Awaited<ReturnType<Add>>,
) {
  const path = order.link.slice(1) + "/"
  const preview = (await add(
    path + "routes",
    { trains: [{ train: train.id }] },
    order.version,
  )) as unknown as { preview: { options: { values: object }[] } }
  return add(path + "allocate", { ...preview.preview.options[0].values, ...verification }, order.version)
}

export const terms = (id: string) => ({
  reference: "RN-" + id,
  place: "Station office",
  issued: day(-6),
  takeover: day(-5),
  consignor_address: "One Road",
  consignee_address: "Two Road",
  carrier_address: "Carrier Center",
  terms: "Terms per reference 32",
  payment: "As contracted",
  scope_authority: "Checked conditions",
  attachments_statement: "None per carrier",
  ...verification,
})

export async function railConsignment(
  add: Add,
  approve: Add,
  order: Awaited<ReturnType<Add>>,
  id: string,
) {
  const path = order.link.slice(1) + "/"
  const preview = (await add(path + "papers", { profile: "local" }, order.version)) as unknown as {
    preview: { options: { values: object }[] }
  }
  const n = await add(
    path + "prepare-local",
    { ...preview.preview.options[0].values, ...terms(id), medium: "electronic" },
    order.version,
  )
  const verified = await approve(
    n.link.slice(1) + "/review",
    { decision: "accept", ...verification },
    n.version,
  )
  return add(
    n.link.slice(1) + "/accept",
    handoff(-101, "REC" + id, { signature: "Certified", original: "Records vault" }),
    verified.version,
  )
}

export async function advanceFile(
  p: Page,
  add: Add,
  job: Awaited<ReturnType<Add>>,
  stages: string[],
  delta = -5,
) {
  const path = "/shipments/" + job.id
  for (const stage of stages) {
    const version = (await currentRecord(p, path)).version
    await add(path.slice(1) + "/advance", { stage, occurred_on: day(delta), ...verification }, version)
  }
}
export async function activeRail(p: Page, add: Add, approve: Add) {
  const setup = await railway(add, approve)
  const train = await plannedTrain(add, setup, { start: -82 })
  const job = await wayJob(add, setup)
  const order = await routeOrder(add, await acceptedOrder(add, setup, job), train)
  const note = await railConsignment(add, approve, order, setup.id)
  await advanceFile(p, add, job, ["booked", "loaded", "departed"])
  return { setup, train, order, note, job }
}
