// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Quote, Rate, Tariff } from "../types"
import { fields, type T } from "../labels"

export type Source = {
  id: number
  batch: number
  filename: string
  created_at: string
  count: number
}
export type Layout = { name: string; header: number; fields: string[]; titles: string[] }
export type Sheet = Layout & {
  size: number
  samples: string[]
  choices: { key: string; zh: string; en: string; required: boolean }[]
  candidates: { row: number; label: string }[]
}
export type Inspection = {
  tabs: Sheet[]
  header_hash: string
  previous: (Source & { fields: string[][] }) | null
}
export type Cargo = { quantity?: string | number; weight?: string; volume?: string }
export type Terms = Tariff &
  Pick<
    Rate,
    | "origin"
    | "destination"
    | "currency"
    | "carrier"
    | "buy"
    | "sell"
    | "equipment"
    | "active"
    | "transit_days"
    | "notes"
    | "valid_from"
    | "valid_until"
  >
export type Warning = {
  code: "inverted" | "expired" | "overlap" | "loss" | "no_higher" | "default_mode" | "default_basis"
  count?: number
  examples?: ({ row: number } | { number: string; active: boolean; id: number; version: number })[]
}
type Cost = Quote["breakdown"][number]
export type Line = {
  row: number
  reference: string
  tiers: number[]
  values: Terms
  warnings: Warning[]
  trial: Cost | { missing: "quantity" | "weight" | "volume" | "range" } | null
  rate?: number
  number?: string
  version?: number
  current?: Terms | null
}
export type Review = {
  lines: Line[]
  count: number
  trial: Cargo
  layout: { tabs: Layout[] }
}
export type Preview = Review & {
  invalid: number
  errors: { sheet: number; row: number; message: string }[]
  ticket: string
  as_of: string
}
export type RecordFile = Review & Source & { author: string; checksum: string }
export const mapped: Record<string, [string, string]> = {
  ...fields,
  direction: ["业务方向", "Direction"],
  reference: ["价目编号", "Line ID"],
  higher: ["允许进档", "Allow as-weight"],
  threshold: ["起算公斤", "From kg"],
  breaks: ["重量档", "Weight breaks"],
  skip: ["忽略", "Skip"],
}
export function title(t: T, key: string) {
  const [name, kg] = key.split("@")
  const field = mapped[name] ? t(...mapped[name]) : name
  return kg ? field + " +" + kg + " kg" : field
}
export function skipped(tabs: Layout[]) {
  return tabs.flatMap((tab) =>
    tab.fields.flatMap((k, n) =>
      k === "skip" ? [tab.name + " · #" + (n + 1) + " " + tab.titles[n]] : [],
    ),
  )
}
