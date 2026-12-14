// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Bill, Line, Summary } from "../billing/data"

export type Scope = {
  cutoff: string
  issue_on: string
  mode: string
  direction: string
  milestone: string
  grouping: string
  currency: string
  party: string
  page: number
}
export type Item = {
  id: number
  number: string
  item: string
  amount: string
  shipment: Line["shipment"] & { direction: string }
  stage: string
  created_on: string
}
export type Blocked = Item & {
  party: string
  currency: string
  reason: string
  source?: { link: string; number: string } | null
}
export type Money = { currency: string; amount: string }
export type Taxed = Money & { tax: string; net: string }
export type Recipient = {
  customer: number
  code: string
  party: string
  address: string
  country: string
  registration: string
  days: number
  site_label: string
  due_on: string
}
export type Group = Recipient & Money & { key: number; rows: Item[] }
export type Candidates = {
  token: string
  scope: Scope
  day: string
  zone: string
  count: number
  lines: number
  pages: number
  totals: Money[]
  blocked: Blocked[]
  documents: Group[]
  office: Bill["office"]
}
export type Selection = {
  token: string
  scope: Scope
  submit: boolean
  items: Array<{ id: number; tax: string }>
}
export type Proposal = {
  digest: string
  scope: Scope
  office: Bill["office"]
  reviewers: number
  submit: boolean
  lines: number
  jobs: number
  remaining: number
  blocked_on_page: number
  totals: Taxed[]
  documents: (Recipient & Taxed & { key: number; rows: (Item & { tax: string })[] })[]
}
export type Run = {
  id: number
  number: string
  actor: string
  issue_on: string
  cutoff: string
  created_at: string
  submitted: boolean
  bills: number
  lines: number
  totals: Taxed[]
  evidence: string
}
export type Overview = Run & {
  proposal?: { id: number; number: string } | null
  advised: boolean
  scope: Scope
  office: Bill["office"]
  digest: string
  remaining: number
  checked: boolean
  documents: (Recipient &
    Taxed & {
      id: number
      number: string
      count: number
      jobs: number
      latest: Pick<
        Summary,
        | "edition"
        | "state"
        | "items"
        | "amount"
        | "current"
        | "credit"
        | "paid"
        | "balance"
        | "due_on"
        | "tax"
        | "jobs"
        | "net"
      >
    })[]
}
