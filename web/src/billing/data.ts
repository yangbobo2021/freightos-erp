// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Row } from "../types"
import { day, money, type T } from "../labels"

export type Group = { direction: "AR" | "AP"; party: string; currency: string }
export type Candidate = Group & {
  multiple_profiles: boolean
  oldest: string
  amount: string
  count: number
  jobs: number
  terms: number | null
  address: string
  due_on: string | null
}
export type Line = {
  charge: number
  number: string
  version: number
  state: string
  item: string
  sequence: number
  shipment: {
    id: number
    number: string
    master: string
    house: string
    reference: string
    origin: string
    destination: string
    booking: string
    mode: string
  }
  amount: string
  estimate: string
  tax: string
  net: string
  variance: string
  credit: string
  current: string
  paid: string
  balance: string
  reason: string
  note: string
  payments: {
    bank_share?: { currency: string; amount: string }
    id: number
    reference: string
    paid_on: string
    amount: string
    remittance: number | null
    reversed_reason: string
  }[]
}
export type Summary = Row &
  Group & {
    reference: string
    issue_on: string
    due_on: string
    state: string
    edition: number
    items: number
    open_items: number
    jobs: number
    amount: string
    tax: string
    net: string
    estimate: string
    variance: string
    credit: string
    current: string
    paid: string
    balance: string
    preparer: string
    preparer_id: number
    reviewer: string
    submitted_at: string | null
    approved_at: string | null
  }
export type Contact = {
  id: number
  event: "delivered" | "disputed" | "resolved"
  occurred_on: string
  channel: string
  party: string
  actor: string
  delivery: string
  reply: string
  reason: string
  evidence: string
  owner: string
  due_on: string | null
}
export type Credit = {
  source: number | null
  id: number
  number: string
  reference: string
  state: "pending" | "approved" | "rejected" | "withdrawn"
  kind: "reduce" | "reverse" | "replace"
  issued_on: string
  prepared: string
  reviewed: string
  decision: string
  reason: string
  evidence: string
  tax: string
  amount: string
  items: {
    charge: number
    number: string
    item: string
    job: string
    before: string
    amount: string
    tax: string
    after: string
    replacement?: number
    replacement_number?: string
  }[]
}
export type Bill = Summary & {
  responsibility?: import("../ownership/data").Summary
  gateway?: { adjustment: boolean; number?: string; link?: string }
  run?: { id: number; number: string } | null
  source: number | null
  credits: Credit[]
  contacts: Contact[]
  lines: Line[]
  reason: string
  memo: string
  evidence: string
  address: string
  tax_id: string
  office: { name: string; code: string; country: string; address: string; tax_id: string }
  history: { edition: number; at: string }[]
}
export function side(s: string, t: T) {
  return s === "AR" ? t("应收", "Receivable") : t("应付", "Payable")
}
export function stateOf(b: Summary, t: T) {
  if (b.state === "issued" && !Number(b.balance)) return t("已结清", "Settled")
  if (b.state === "issued" && b.due_on < day()) return t("已逾期", "Overdue")
  if (b.state === "issued" && Number(b.paid)) return t("部分核销", "Partially settled")
  return states(t)[b.state] || b.state
}
export function states(t: T): Record<string, string> {
  return {
    draft: t("草稿", "Draft"),
    review: t("待复核", "In review"),
    returned: t("已退回", "Returned"),
    issued: t("已开立", "Issued"),
    held: t("有异议", "Disputed"),
    adjusting: t("更正待审", "Credit pending"),
    cancelled: t("已撤销", "Cancelled"),
    void: t("已冲销", "Reversed"),
  }
}
export function amount(x: string, currency: string) {
  return currency + " " + money(x, currency)
}
export { milli as thousandths, amount as decimal } from "../prices"
