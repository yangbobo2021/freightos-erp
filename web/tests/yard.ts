// SPDX-FileCopyrightText: 2026 yangbobo2021
import { type Add } from "./support"
import { points, fileEvidence } from "./road"
import { utc } from "./river"

export async function terminal(add: Add) {
  const locations = await points(add)
  const { first, id, customer } = locations
  const code = "WEST" + id
  const yard = await add("work/yards/0/new", { site: first.id, code, kind: "multi", ...fileEvidence })
  const facility = (code: string, kind: string, attrs: object = {}) =>
    add("work/yard-points/0/new", {
      yard: yard.id,
      code,
      area: "North",
      gross: 46000,
      kind,
      ...fileEvidence,
      ...attrs,
    })
  const gate = await facility("GT", "gate")
  const dock = await facility("D1", "dock")
  const scale = await facility("W1", "scale")
  const driver = "D" + id,
    plate = "VN" + id,
    reference = "ARR" + id
  const details = {
    driver,
    plate,
    reference,
    duration: "30",
    height: "3.6",
    gross: "10400",
    cargo: "4200",
  }
  const visit = async (attrs: object = {}) => {
    const preview = (await add("work/yard-visits/0/slots", {
      yard: yard.id,
      customer: customer.id,
      service: "unload",
      vehicle: "rigid",
      ...details,
      earliest: utc(-6),
      latest: utc(-4),
      ...attrs,
    })) as unknown as { preview: { options: { values: object }[] } }
    return add("work/yard-visits/0/new", { ...preview.preview.options[0].values, ...fileEvidence })
  }
  return { ...locations, yard, code, facility, gate, dock, scale, details, visit }
}
