// SPDX-FileCopyrightText: 2026 yangbobo2021
import { type Page } from "@playwright/test"
import { type Add, unique, currentRecord } from "./support"
import { day } from "../src/labels"

export const evidence = { evidence: "Operator authority recorded" }
export const hour = (offset: number) =>
  new Date(Date.now() + 3600000 * offset).toISOString().slice(0, 16)
export const utc = (offset: number) => hour(offset) + ":00Z"

export async function canal(add: Add, approve: Add, eni = "") {
  const id = unique()
  const carrier = await add("customers", { name: "Inland " + id })
  const accept = async (slug: string, fields: object) => {
    const r = await add("work/river-" + slug + "/0/new", { ...fields, ...evidence })
    return approve(r.link.slice(1) + "/review", { decision: "accept", ...evidence }, r.version)
  }
  const term = async (k: string, place: string) => {
    const t = await accept("terminals", {
      network: "NET" + id,
      code: k + id,
      name: "Quay " + k + id,
      operator: carrier.id,
      place,
      ris: eni ? place + "00001TEST100001" : "",
      zone: "Europe/Amsterdam",
      address: "Harbour " + id,
      transfer: 30,
      refresh: 360,
      services: ["box", "break", "dry", "ocean", "road", "transfer"].map((service) => ({ service })),
    })
    const window = await accept("windows", {
      terminal: t.id,
      berth: "Dock-" + k + id,
      start: utc(-110),
      end: utc(72),
      setup: 10,
      moves_hour: 12,
      kg_hour: 100000,
      reference: "Q" + id + k,
    })
    return { ...t, code: k + id, window }
  }
  const a = await term("RTM", "NLRTM"),
    b = await term("ANT", "BEANR")
  const limits = {
    payload: 900000,
    volume: 1000,
    teu: 100,
    plugs: 15,
    start: day(-30),
    end: day(30),
    reference: "CH" + id,
  }
  const boat = await accept("fleet", {
    scheme: eni ? "eni" : "local",
    authority: "Registry " + id,
    serial: eni || "V" + id,
    name: "Arrow " + id,
    flag: "NL",
    owner: carrier.id,
    tenure: "lease",
    kind: "self",
    inspection: day(40),
    ...limits,
    services: ["box", "dry", "break"].map((service) => ({ service })),
    categories: [{ category: "general" }],
  })
  const contract = await accept("sets", {
    name: "Group " + id,
    operator: carrier.id,
    lead: boat.id,
    ...limits,
  })
  return { a, b, id, carrier, contract, boat, accept }
}

type Plan = { preview: { options: { values: object }[] } }
export const proofAt = (n: number, reference: string) => ({ at: utc(n), reference, ...evidence })
export async function connection(p: Page, add: Add, s: Awaited<ReturnType<typeof canal>>, h = -60) {
  const preview = (await add("work/river-voyages/0/plan", {
    voyage: "RUN-" + s.id,
    formation: s.contract.id,
    earliest: utc(h),
    latest: utc(h + 20),
    stops: [s.a, s.b].map((t, i) => ({ terminal: t.id, moves: 10, sail: i * 180 })),
  })) as unknown as Plan
  const run = await add("work/river-voyages/0/new", {
    ...preview.preview.options[0].values,
    ...evidence,
  })
  const path = run.link.slice(1)
  const detail = await currentRecord(p, run.link)
  let item = await add(path + "/request", proofAt(h - 10, "DOCK" + s.id), run.version)
  for (const v of detail.content.extra.calls) {
    item = await add(
      path + "/reply",
      {
        ...proofAt(h - 9, "ACK" + v.seq + s.id),
        seq: v.seq,
        response: "accept",
        visit: "CALL" + v.seq + s.id,
        start: v.start,
        end: v.end,
      },
      item.version,
    )
  }
  return item
}

export async function riverFreight(
  add: Add,
  s: Awaited<ReturnType<typeof canal>>,
  options: { direction?: string; equipment?: string; code?: string } = {},
) {
  const lane = {
    origin: "NLRTM",
    destination: "BEANR",
    mode: "river",
    direction: options.direction ?? "import",
  }
  const customer = await add("customers", { name: "Goods " + s.id })
  const master = await add("consols", {
    ...lane,
    carrier: "River Lines",
    vessel: "Arrow",
    voyage: "RUN-" + s.id,
    mbl: "RMB-" + s.id,
    etd: day(-5),
    eta: day(5),
  })
  const job = await add("shipments", {
    ...lane,
    consol: master.id,
    customer: customer.id,
    equipment: options.equipment ?? "40GP",
    quantity: 1,
    hbl: "RHB-" + s.id,
    shipper: "Delta",
    consignee: "Dock",
    booking: "BOOK-" + s.id,
    goods: "Auto parts",
    weight: "12000",
    packages: 10,
    volume: 24,
  })
  const box = await add("containers", {
    shipment: job.id,
    code: options.code ?? containerId(s.id),
    seal: "SEAL-" + s.id,
  })
  const r = await add("work/river-orders/0/new", {
    shipment: job.id,
    service: "box",
    operator: s.carrier.id,
    reference: "ORDER-" + s.id,
    origin: s.a.id,
    destination: s.b.id,
    ready: utc(-80),
    deadline: utc(24),
    ...evidence,
  })
  return { customer, master, job, box, r }
}

export function containerId(id: string) {
  const prefix = "EXAU" + String(parseInt(id, 16) % 1000000).padStart(6, "0")
  const symbols = "0123456789A_BCDEFGHIJK_LMNOPQRSTU_VWXYZ"
  const check = ([...prefix].reduce((sum, c, i) => sum + symbols.indexOf(c) * 2 ** i, 0) % 11) % 10
  return prefix + check
}

export async function activeOrder(add: Add, r: Awaited<ReturnType<Add>>, id: string) {
  const path = r.link.slice(1)
  const sent = await add(path + "/submit", proofAt(-100, "REQ" + id), r.version)
  return add(path + "/accept", proofAt(-95, "CON" + id), sent.version)
}

export async function loadedBarge(p: Page, add: Add, approve: Add, eni = "") {
  const s = await canal(add, approve, eni)
  const run = await connection(p, add, s)
  const data = await riverFreight(add, s)
  const path = data.r.link.slice(1)
  const lot = await add(
    path + "/lot",
    {
      mark: "UNIT-" + s.id,
      box: data.box.id,
      owner: s.carrier.id,
      tare: 2300,
      gross_limit: 30000,
      items: [{ packages: 10, weight: 12000, volume: 24 }],
      ...evidence,
    },
    data.r.version,
  )
  const booked = await activeOrder(add, lot, s.id)
  const plan = (await add(path + "/routes", {}, booked.version)) as unknown as Plan
  const order = await add(
    path + "/assign",
    { ...plan.preview.options[0].values, ...evidence },
    booked.version,
  )
  return { s, run, ...data, order }
}

export function terminalEvents(template: string) {
  const [header, ...rows] = template.trim().split(/\r?\n/)
  const events = rows.flatMap((s, i) => {
    const h = -60 + i * 4
    const ids = s.split(",").slice(0, 7)
    return [
      ["nominate", utc(h - 4), "AUTH", "", "customer", "", "", utc(12)],
      ["query", utc(h - 3), "Q1", "", "", "", "", ""],
      ["status", utc(h - 2), "S1", "Q1", "", "ready", "", ""],
      ["send", utc(h - 1), "M1", "", "", "", "", ""],
      ["accept", utc(h - 0.5), "R1", "M1", "", "", utc(h - 1), utc(h + 2)],
    ].map((e) => [...ids, ...e, "Approved return"].join(","))
  })
  return [header, ...events].join("\n")
}
