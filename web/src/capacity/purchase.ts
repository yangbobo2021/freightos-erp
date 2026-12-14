// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Fee } from "./data"

export type Payable = {
  id: number
  number: string
  party: string
  item: string
  currency: string
  amount: string
  state: string
  invoice: string
  paid: string
  outstanding: string
  bill: null | {
    id: number
    number: string
    reference: string
    state: string
    amount: string
    tax: string
    edition: number
  }
  claim?: string | null
  exact?: boolean
  item_match?: boolean
  total_match?: boolean
}
type Decision = {
  id: number
  revision: number
  active: boolean
  original: Payable[]
  added: boolean
  evidence: string
  at: string
  actor: string
  removed: string | null
  reason: string
  removed_by: string
}
type Totals = Record<
  "actual" | "waiting" | "linked" | "variance" | "paid" | "outstanding",
  string | null
>
export type Purchase = {
  draw: number
  draw_number: string
  slot: number
  party: string
  currency: string
  expected: string
  changed: boolean
  lines: Fee[]
  state: string
  shipment: number
  stage: string
  number: string
  customer: string
  carrier: string
  label: [string, string]
  summary: Totals & { status: string }
  linked: number | null
  checked: Payable[]
  history: Decision[]
  candidates: Payable[]
  other: Payable[]
  suggestion: string
  suggested: number[]
  available: boolean
  allow_estimate: boolean
  ticket: string
}
export type Desk = { currency: string; may: boolean; rows: Purchase[] }
export function changed(row: Purchase) {
  const s = row.summary
  if (s.status === "released") return row.checked.some((c) => c.state !== "void")
  return row.changed || ["held", "reversed", "partial"].includes(s.status) || !!Number(s.variance)
}
