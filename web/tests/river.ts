// SPDX-FileCopyrightText: 2026 yangbobo2021
import { type Add, unique } from "./support"
import { day } from "../src/labels"

export const evidence = { evidence: "Operator authority recorded" }
export const hour = (offset: number) =>
  new Date(Date.now() + 3600000 * offset).toISOString().slice(0, 16)
export const utc = (offset: number) => hour(offset) + ":00Z"

export async function canal(add: Add, approve: Add) {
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
    scheme: "local",
    authority: "Registry " + id,
    serial: "V" + id,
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
