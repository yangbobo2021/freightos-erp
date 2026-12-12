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
