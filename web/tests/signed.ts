// SPDX-FileCopyrightText: 2026 yangbobo2021
import { day } from "../src/labels"
import { unique, type Add } from "./support"

export async function signedDelivery(add: Add, n = -8) {
  const key = unique(),
    party = "Skylight " + key
  const client = await add("customers", { name: party, address: "2 Station Road", terms_days: 30 })
  const route = { origin: "CNPVG", destination: "DEFRA", mode: "air", direction: "export" }
  const c = await add("consols", {
    ...route,
    carrier: "Pine",
    mbl: "MAWB-" + key,
    voyage: "PN2",
    vessel: "A350",
    etd: day(n - 2),
    eta: day(n - 1),
  })
  const job = await add("shipments", {
    ...route,
    customer: client.id,
    consol: c.id,
    booking: "BK-" + key,
    goods: "Knitwear",
    weight: "42",
    volume: "0.6",
    equipment: "LOOSE",
    quantity: 1,
    packages: 4,
    direct: true,
  })
  let version = job.version
  for (const stage of ["booked", "loaded", "cleared", "departed", "arrived", "delivered"]) {
    const offset = stage === "delivered" ? n : stage === "arrived" ? n - 1 : n - 2
    version = (
      await add(
        "shipments/" + job.id + "/advance",
        { stage, evidence: "Verified " + stage, occurred_on: day(offset) },
        version,
      )
    ).version
  }
  const base = { party, direction: "AR", shipment: job.id, currency: "USD" }
  const first = await add("charges", { ...base, item: "Air freight", amount: "860.11" })
  const second = await add("charges", { ...base, item: "Collection", amount: "245" })
  const report = "/analytics?report=billflow&currency=USD&f_customer=" + client.id
  return { party, client, job, first, second, base, report }
}
