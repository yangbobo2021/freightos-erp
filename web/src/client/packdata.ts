// SPDX-FileCopyrightText: 2026 yangbobo2021
import { type T, fields } from "../labels"
import { type Vocabulary, nameOf, categories } from "../movement"
export const path = "/client/packing"
export const statuses: Vocabulary = {
  draft: ["草稿", "Draft"],
  submitted: ["核收中", "In review"],
  change: ["待我补正", "Correction requested"],
  accepted: ["已核收", "Accepted"],
  withdrawn: ["已撤回", "Withdrawn"],
  void: ["已终止", "Closed"],
}
export const columns: Vocabulary = {
  unit: ["单元序号", "Unit no."],
  goods: fields.goods,
  sku: ["货号", "SKU"],
  country: ["原产国代码", "Origin country code"],
  category: ["货类", "Cargo"],
  packages: fields.packages,
  package_type: ["包装类型", "Packaging"],
  weight: fields.weight,
  net: ["净重 (kg)", "Net (kg)"],
  volume: fields.volume,
  length_cm: ["长 (cm)", "Length (cm)"],
  width_cm: ["宽 (cm)", "Width (cm)"],
  height_cm: ["高 (cm)", "Height (cm)"],
  lot: ["批次", "Lot"],
  serial: ["序列号", "Serial"],
  marks: ["唛头", "Marks"],
  temp_min: ["最低温度 °C", "Min. °C"],
  temp_max: ["最高温度 °C", "Max. °C"],
}
export type Values = Record<string, string | number>
export type Summary = {
  id: number
  version: number
  number: string
  reference: string
  mode: string
  direction: string
  origin: string
  destination: string
  stage: string
  state: string
  plan: string
}
export type Job = Omit<Summary, "id" | "version" | "state" | "stage" | "plan"> & {
  equipment: string
  quantity: number
  category: string
  weight: string | null
  volume: string | null
  packages: number | null
  house: string
  direct: string
}
export type Total = { packages: number; weight: string; net: string | null; volume: string }
export type Line = Values & {
  unit: number
  first: number
  last: number
  goods: string
  country: string
  package_type: string
  category: string
}
export type Manifest = {
  reference: string
  note: string
  shipment: Job
  lines: Line[]
  groups: (Total & { unit: number })[]
  totals: Total
}
export type Pack = {
  id: number
  version: number
  shipment: Job
  stage: string
  state: string
  number: string
  revision: number
  load_version: number
  valid: boolean
  editable: boolean
  draft: Values[]
  draft_reference: string | null
  draft_note: string | null
  closing: string
  reopening: string
  current: Manifest | null
  digest: string | null
  differences: string[]
  history: {
    revision: number
    created_at: string
    checksum: string
    result: string
    answer: string
    revoked_at: string | null
    revoked_note: string
  }[]
}
export const numbers = [
  "packages",
  "unit",
  "weight",
  "volume",
  "net",
  "width_cm",
  "height_cm",
  "length_cm",
  "temp_min",
  "temp_max",
]
export function strip(rows: Values[]) {
  return rows.map((row) =>
    Object.fromEntries(Object.entries(row).filter(([k, v]) => k in columns && v !== "" && v != null)),
  )
}
export function amount(value?: number | string | null) {
  return value == null || value === ""
    ? "—"
    : Number(value).toLocaleString("en-US", { maximumFractionDigits: 3 })
}
export function shipmentText(t: T, j: Job) {
  return (
    nameOf(t, categories, j.category) +
    " · " +
    amount(j.packages) +
    " " +
    t("件", "pcs") +
    " · " +
    amount(j.weight) +
    " kg · " +
    amount(j.volume) +
    " m³"
  )
}
