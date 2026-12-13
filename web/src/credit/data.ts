// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Row } from "../types"
import type { T } from "../labels"

export type Gate = "booking" | "release"
export type Exposure = {
  currency: string
  number: string
  policy: number | null
  reasons: string[]
  count: number
  oldest: number
  limit: string | null
  free: string | null
  blocked: string
  used: string
  job: string
  open: string
  estimated: string
  overdue: string
  approval?: string
  stopped?: boolean
}
export type Check = { controlled: boolean; blocked: Gate[]; details: Record<Gate, Exposure[]> | null }
export type Credit = Row & {
  state: "review" | "active" | "superseded" | "rejected" | "retired" | "cancelled" | "revoked"
  kind: "limit" | "hold" | "retire" | "exception"
  customer: number
  customer_name: string
  customer_number: string
  currency: string
  ceiling: string
  grace_days: number
  include_estimates: boolean
  expires: string | null
  expired: boolean
  shipment: number | null
  job: string
  previous: number | null
  previous_number: string
  gate: Gate
  applicant: string
  reviewer: string
  reviewed_at: string | null
  current: Exposure | null
}
export type Policy = Credit & {
  reason: string
  evidence: string
  opinion: string
  exposure: Exposure
  decision_basis: Exposure | Record<string, never>
  changes: Pick<Credit, "id" | "number" | "kind" | "state" | "job">[]
  withdrawal: { actor: string; reason: string; at: string } | null
}
export type Line = {
  id: number
  number: string
  shipment: number | null
  job: string
  item: string
  state: string
  party: string
  amount: string
  invoice: string
  due_on: string | null
}
export const actions = (t: T) => ({
  limit: t("调整额度", "Revise limit"),
  hold: t("暂停授信", "Suspend credit"),
  retire: t("停用控制", "Retire control"),
  exception: t("申请单票例外", "Request exception"),
  approve: t("批准申请", "Approve"),
  reject: t("拒绝申请", "Reject"),
  cancel: t("撤回申请", "Withdraw"),
  revoke: t("撤销例外", "Revoke exception"),
})
export type Action = keyof ReturnType<typeof actions>
export const kinds = (t: T) => ({
  limit: t("授信额度", "Facility"),
  hold: t("暂停授信", "Suspension"),
  retire: t("停用控制", "Retirement"),
  exception: t("单票例外", "Job exception"),
})
export const states = (t: T) => ({
  review: t("待复核", "In review"),
  active: t("已生效", "Active"),
  superseded: t("已替换", "Superseded"),
  rejected: t("已拒绝", "Rejected"),
  retired: t("已停用", "Retired"),
  cancelled: t("已撤回", "Withdrawn"),
  revoked: t("已撤销", "Revoked"),
})
export const gates = (t: T) => ({ booking: t("订舱", "Booking"), release: t("交付", "Delivery") })
export function reasons(row: Exposure, t: T) {
  const labels: Record<string, string> = {
    limit: t("超出额度", "Over limit"),
    arrears: t("超过宽限期", "Past grace"),
    hold: t("暂停授信", "Suspended"),
    expired: t("额度过期", "Expired"),
    uncovered: t("币种未授权", "Missing facility"),
  }
  return row.reasons.map((k) => labels[k]).join(" · ")
}
