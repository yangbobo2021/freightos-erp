// SPDX-FileCopyrightText: 2026 yangbobo2021
import { type Add, unique } from "./support"
import { day } from "../src/labels"

export async function direct(add: Add, prefix: string, pieces: number) {
  const customer = await add("customers", { name: "Riverside " + unique() })
  const lane = { origin: "CNPVG", destination: "DEFRA", mode: "air" }
  const c = await add("consols", {
    ...lane,
    carrier: "Pine Air",
    vessel: "A330",
    voyage: "PN309",
    etd: day(4),
    eta: day(5),
    mbl: prefix + "-12345675",
  })
  const qty = { weight: "410", volume: "1.2" }
  const job = await add("shipments", {
    ...lane,
    ...qty,
    consol: c.id,
    customer: customer.id,
    quantity: 1,
    equipment: "LOOSE",
    goods: "Textiles",
    direct: true,
    packages: pieces,
    shipper: "Moda & Co.",
    consignee: "Konrad & Co.",
  })
  const file = await add("work/air-files/0/new", {
    ...qty,
    consol: c.id,
    pieces,
    origin_agent: "Yard",
    destination_agent: "Linden",
    prealert: unique(),
  })
  return { file, job, customer }
}
