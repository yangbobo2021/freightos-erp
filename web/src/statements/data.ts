// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Page } from "../types"
import type { T } from "../labels"

export type Period = {
  from_on: string
  as_of: string
  direction: "AR" | "AP"
  party?: string
  currency?: string
  q?: string
}
export const buckets = ["current", "late30", "late60", "late90", "older"] as const
export type Summary = {
  party: string
  currency: string
  count: number
  items: number
  inferred: boolean
  overdue: string
  opening: string
  transfer?: string
  booked: string
  credits: string
  bank: string
  reversed: string
  fx_applied?: string
  fx_cash?: string
  offset: string
  restored: string
  closing: string
  tax: string
  advance_opening: string
  advances: string
  refunds: string
  available: string
  cash: string
} & Record<(typeof buckets)[number], string>
export type List = Page<Summary> & { period: Period; office: string; totals: Record<string, Summary> }
export type Event = {
  day: string
  event: string
  reference: string
  invoice: string
  charge: number | null
  number: string
  item: string
  job: string
  shipment: number | null
  remittance: number | null
  transaction: string
  inferred: boolean
  delta: string
  cash_delta?: string
  funds: string
  tax: string
  balance: string
  available: string
}
export type OpenItem = {
  charge: number
  number: string
  job: string
  shipment: number | null
  item: string
  issued: string
  due: string
  days: number
  invoice: string
  amount: string
  paid: string
  balance: string
  inferred: boolean
}
export type Report = {
  period: Period
  office: string
  summary: Summary
  history: Event[]
  open: OpenItem[]
  digest: string
}
export type Edition = Period & {
  version?: number
  threads?: import("./response").Thread[]
  id: number
  number: string
  actor: string
  created_at: string
  digest: string
  summary: Summary
  report: Report
}
export const eventNames = (t: T): Record<string, string> => ({
  opening: t("期初转入", "Balance brought forward"),
  opening_return: t("期初转回", "Balance returned"),
  invoice: t("开立", "Invoice"),
  payment: t("收付", "Bank settlement"),
  fx_payment: t("异币抵账", "Cross-currency settlement"),
  fx_reversal: t("异币抵账冲回", "Settlement reversed"),
  fx_cash: t("异币银行收付", "Cross-currency bank transfer"),
  fx_return: t("异币银行冲回", "Bank transfer reversed"),
  reversal: t("收付冲回", "Reversal"),
  credit: t("冲减", "Credit"),
  void: t("作废", "Void"),
  advance: t("预收预付", "Advance"),
  refund: t("退回", "Refund"),
  offset: t("抵扣", "Applied advance"),
  restore: t("抵扣冲回", "Reinstatement"),
})
export const ageNames = (t: T) => [
  t("未逾期", "Current"),
  t("1–30 天", "1–30 days"),
  t("31–60 天", "31–60 days"),
  t("61–90 天", "61–90 days"),
  t("超过 90 天", "Over 90"),
]
