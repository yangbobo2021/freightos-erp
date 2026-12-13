// SPDX-FileCopyrightText: 2026 yangbobo2021
import { type Page } from "@playwright/test"
import { day } from "../src/labels"
import { type Add, unique, peerAccess, open, dialog, save, field } from "./support"

export async function invoiced(
  add: Add,
  manager: Page,
  account?: { party: string; id: number },
  value = "145.81",
) {
  const ref = "ARD-" + unique()
  const party = account?.party || "Toronto Textiles " + unique()
  const customer = account?.id || (await add("customers", { name: party })).id
  const job = await add("shipments", {
    origin: "CNSHA",
    destination: "CAVAN",
    customer,
    equipment: "20GP",
    quantity: 1,
    hbl: "H" + ref,
  })
  const fee = await add("charges", {
    shipment: job.id,
    party,
    currency: "CAD",
    amount: value,
    direction: "AR",
    item: "Terminal handling",
  })
  const draft = await add("bills", {
    issue_on: day(),
    due_on: day(7),
    lines: [{ charge: fee.id, version: fee.version, amount: value, note: "Crane service" }],
    reference: ref,
    submit: true,
    evidence: "OFFICE-EVIDENCE",
  })
  const post = await peerAccess(manager)
  const bill = await post("bills/" + draft.id + "/approve", {}, draft.version)
  return { bill, party, customer, ref, fee }
}

export async function deliverBill(p: Page, id: number) {
  await p.goto("/bills/" + id)
  await open(p, "门户交付")
  await field(dialog(p), "contact").selectOption({ index: 1 })
  await save(p, "确认发布")
}
