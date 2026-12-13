// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { T } from "../labels"
export type Band = "window" | "later" | "unknown" | "held"
export type Split = { AR: string; AP: string; net: string; count: number }
export type Daily = Split & { date: string; cumulative: string }
export type Group = { currency: string; daily: Daily[]; buckets: Record<Band, Split> }
export type Item = {
  party: string
  currency: string
  direction: "AR" | "AP"
  charge: number | null
  number: string
  bill: number | null
  invoice: string
  job: string
  shipment: number | null
  item: string
  amount: string
  method: string
  band: Band
  scheduled: string | null
  planned: string | null
  due: string | null
  order: number | null
  order_number: string
  promise: number | null
  promise_number: string
  sample: {
    sample: number
    settled: number
    censored: number
    age: number
    median: number | null
  } | null
}
export type Flow = {
  as_of: string
  through: string
  zone: string
  digest: string
  focus: string | null
  totals: Group[]
  count: number
  results: Item[]
  method: string
  lookback: number
  min_sample: number
  min_settled: number
}
export const basis = (t: T): Record<string, string> => ({
  terms: t("账单到期日", "Invoice terms"),
  history: t("历史结清速度", "Prior settlement"),
  promise: t("付款承诺", "Promise"),
  missed: t("承诺逾期", "Missed promise"),
  payment: t("已批付款", "Approved payment"),
  advance: t("已批预款", "Approved advance"),
  refund: t("已批退款", "Approved refund"),
  hold: t("暂停核销", "On hold"),
  expired: t("原计划过期", "Missed plan"),
  pending: t("等待复核", "Pending review"),
  check: t("余额待核对", "Reconcile"),
  overdue: t("已过到期日", "Past due"),
})
export const bands = (t: T): Record<Band, string> => ({
  window: t("期间内", "In period"),
  later: t("以后", "Later"),
  unknown: t("待确认", "Unscheduled"),
  held: t("暂停", "On hold"),
})
