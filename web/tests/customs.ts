// SPDX-FileCopyrightText: 2026 yangbobo2021
import { day } from "../src/labels"
import type { Add } from "./support"

export async function prepareEntry(add: Add, review: Add, key: string) {
  const party = "Station " + key
  const owner = await add("customers", { name: party })
  const job = await add("shipments", {
    customer: owner.id,
    mode: "air",
    direction: "import",
    origin: "CNPVG",
    destination: "GBLHR",
    shipper: "Factory",
    consignee: party,
    goods: "Sample",
    weight: "10",
    volume: "1",
    packages: 1,
    incoterm: "FCA",
    equipment: "LOOSE",
    quantity: 1,
  })
  const cargo = await add("cargo", {
    shipment: job.id,
    goods: "Rivulet",
    country: "CN",
    sku: key,
    weight: "10",
    packages: 1,
    package_type: "BOX",
    volume: "1",
    value: "25",
    currency: "GBP",
  })
  const book = await add("work/tariff-books/0/new", {
    code: key,
    edition: "A",
    jurisdiction: "GB",
    flow: "import",
    valid_from: day(-2),
    valid_until: day(5),
    source: "Lab",
    evidence: "Verified",
    data: "code,description,hierarchy,unit,usable,note\n12345678,Rivulet " + key + ",,pcs,1,Sample\n",
  })
  const ok = { decision: "accept", evidence: "Checked" }
  await review(book.link.slice(1) + "/review", ok, book.version)
  const query = (await add("work/classifications/0/recommend", {
    owner: owner.id,
    sku: key,
    name: "Rivulet " + key,
    material: "Stone",
    origin: "CN",
    purpose: "Display",
    jurisdiction: "GB",
    flow: "import",
    valid_from: day(-1),
  })) as unknown as { preview: { options: { values: object }[] } }
  const result = await add("work/classifications/0/new", {
    ...query.preview.options[0].values,
    rationale: "Sample",
    evidence: "Reviewed",
  })
  const reviewed = await review(result.link.slice(1) + "/review", ok, result.version)
  await add(result.link.slice(1) + "/apply", { cargo: cargo.id, evidence: "Applied" }, reviewed.version)
  const doc = await add("documents", {
    shipment: job.id,
    kind: "invoice",
    filename: "Sample-" + key,
    text:
      "Invoice No. CD-" +
      key +
      "\nDate: " +
      day(-1) +
      "\nCurrency: GBP\nSKU,Qty,Unit,Amount,Net,Gross,Packages\n" +
      key +
      ",3,EA,25,9.1,10,1\nTotal: GBP 25.00",
  })
  await add("documents/" + doc.id + "/review", { fields: {}, note: "Checked" }, doc.version)
  return { party, owner, job, cargo, doc }
}
export async function approvedDeclaration(add: Add, review: Add, key: string) {
  const info = await prepareEntry(add, review, key)
  const { job, party, doc } = info
  const entry = await add("work/entries/0/new", {
    shipment: job.id,
    jurisdiction: "GB",
    flow: "import",
    procedure: "TEST",
    office: "TEST-1",
    representation: "direct",
    declarant: "Agent",
    declarant_id_code: "AG1",
    party,
    party_id_code: key,
    incoterm: "FCA",
    named_place: "Shanghai",
    transport: key,
    applicable_on: day(),
    due: day(4),
    evidence: "Mandate",
  })
  const url = entry.link.slice(1)
  const aligned = (await add(url + "/align", { document: doc.id }, entry.version)) as unknown as {
    preview: { options: { values: object }[] }
  }
  const inv = await add(
    url + "/invoice",
    { ...aligned.preview.options[0].values, evidence: "Confirmed" },
    entry.version,
  )
  const sent = await add(url + "/submit", { evidence: "Ready" }, inv.version)
  const approved = await review(
    url + "/review",
    { decision: "accept", evidence: "Approved" },
    sent.version,
  )
  return { ...info, entry: approved }
}
