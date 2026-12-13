// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Customer, Draft, Row } from "../types"
import type { Vocabulary } from "../movement"

export type Terms = { parties: Vocabulary; uses: Vocabulary }
export type Card = Pick<
  Customer,
  | "id"
  | "number"
  | "version"
  | "name"
  | "local_name"
  | "registration"
  | "country"
  | "active"
  | "duplicate_of"
>
export type Match = Card & {
  score: number
  signals: Record<string, number>
  phone: string
  email: string
  aliases: string[]
  address: string
}
export type Check = {
  id: number
  version: number
  source: Card
  keeper: Card
  by: string
  at: string
  evidence: string
  decision: string
  revoked: string | null
  reason: string
  revoked_by: string
  current: boolean
  basis: {
    score: number
    signals: Record<string, number>
    left: Card
    right: Card
    source_version: number
    keeper_version: number
  }
}
export type Site = Row & {
  party: number
  party_name: string
  uses: string[]
  label: string
  place: string
  country: string
  city: string
  time_zone: string
  address: string
  region: string
  postal: string
  contact: string
  email: string
  phone_country: string
  phone: string
  international: string
  notes: string
  active: boolean
}
export type Goods = Row & {
  customer: number | null
  customer_name: string
  sku: string
  goods: string
  translation: string
  country: string
  package_type: string
  hs_code: string
  category: string
  temp_min: string | null
  temp_max: string | null
  length_cm: string | null
  width_cm: string | null
  height_cm: string | null
  notes: string
  active: boolean
}
export type Directory = {
  id: number
  version: number
  keeper: Card | null
  parent: Card | null
  duplicates: Card[]
  children: Card[]
  peers: (Card & { segments: string[] })[]
  matches: Match[]
  decisions: Check[]
  sites: Site[]
  products: Goods[]
}
export type Reference = { id: number; version: number; site?: number; site_version?: number }
export type Snapshot = Pick<Row, "id" | "number" | "version"> &
  Partial<Site> &
  Partial<Goods> & { name?: string; customer_id?: number | null; registration?: string; site?: Site }
export type Entry = Snapshot & { ref: Reference }
export type Reuse = Record<string, Entry>
export type Slots = Record<string, Snapshot>
export const toReferences = (rows: Reuse) =>
  Object.fromEntries(Object.entries(rows).map(([k, v]) => [k, v.ref]))
export const fromLines = (s: Draft[string]) =>
  String(s || "")
    .split(/[;；\n]+/)
    .map((x) => x.trim())
    .filter(Boolean)
export const reasons: Vocabulary = {
  name: ["名称或别名相同", "Same name or alias"],
  similar: ["名称相近", "Similar name"],
  phone: ["电话相同", "Same phone"],
  email: ["邮箱相同", "Same email"],
  registration: ["登记号相同", "Same registration"],
  address: ["地址相同", "Same address"],
}
export function incoming(c?: Customer): Draft {
  return {
    also: c?.aliases?.join("\n") || "",
    tags: c?.segments?.join("；") || "",
    types: c?.relations?.join(",") || "customer",
  }
}
export function company(d: Draft) {
  return {
    aliases: fromLines(d.also),
    segments: fromLines(d.tags),
    relations: String(d.types || "")
      .split(",")
      .filter(Boolean),
    ...Object.fromEntries(
      [
        "id",
        "name",
        "address",
        "phone",
        "email",
        "country",
        "phone_country",
        "registration",
        "local_name",
        "locale",
      ]
        .filter((key) => d[key] != null)
        .map((key) => [key, d[key]]),
    ),
  }
}
