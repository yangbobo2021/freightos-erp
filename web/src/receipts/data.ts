// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Vocabulary } from "../movement"
export const statuses: Vocabulary = {
  pending: ["待核实", "To review"],
  withdrawn: ["已撤回", "Withdrawn"],
  returned: ["已退回", "Returned"],
  confirmed: ["已核实", "Confirmed"],
  partial: ["部分冲回", "Partially reversed"],
  reversed: ["已冲回", "Reversed"],
}

export type Summary = {
  id: number
  version: number
  number: string
  state: string
  currency: string
  amount: string
  effective: string
  reference: string
  paid_on: string
  at: string
  decision: string | null
  count: number
  booked_on: string | null
}
export type Detail = Summary & {
  sender: string
  note: string
  filename: string
  checksum: string
  size: number
  reply: string
  items: { delivery: number | null; amount: string; reference: string }[]
}
export type Inbox = Summary & {
  company: string
  contact: string
  reviewer: string
  receipt: number | null
  receipt_number: string
  action: string
}
export type Found = {
  id: number
  number: string
  version: number
  paid_on: string
  amount: string
  reference: string
  exact: boolean
  linked: boolean
  same_ref: boolean
  can_link: boolean
  days: number
  cash: boolean
  reversed: boolean
}
export type Plan = {
  digest: string
  duplicate_check: boolean
  links: number[]
  blocks: string[]
  difference?: string
  bills: {
    bill: number
    version: number
    invoice: string
    amount: string
    observed: string
    balance: string
  }[]
  items: {
    charge: number
    number: string
    bill: number
    invoice: string
    job: string
    item: string
    balance: string
    amount: string
    after: string
  }[]
  matches: Found[]
  findings: { reference: boolean; amount: boolean; currency: boolean; bills: string[] } | null
}
export type Review = Omit<Detail, "items"> &
  Inbox & {
    items: (Detail["items"][number] & { bill: number; observed: string; delivery_number: string })[]
    evidence: string
    text: string
    plan: Plan
  }

export const blocks: Vocabulary = {
  scope: ["已停止展示或客户归属改变", "Delivery hidden or account changed"],
  hold: ["账单已暂停或已冲销", "Invoice on hold or reversed"],
  invalid: ["原费用关联已变化", "Charge association changed"],
  balance: ["未结余额不足，请核对已有流水", "Insufficient open balance. Check existing receipts."],
  many: ["相近流水过多，请逐笔核查", "Too many candidates. Check receipts individually."],
  limit: ["超过 100 项，请分批处理", "Over 100 lines. Process in batches."],
  reference: ["已有同参考号流水", "Payer reference is already recorded"],
}
