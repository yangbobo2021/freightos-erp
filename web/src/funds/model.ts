// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Row } from "../types"
import type { T } from "../labels"
import type { Group } from "../billing/data"

export type Request = Row &
  Group & {
    state:
      | "review"
      | "approved"
      | "rejected"
      | "cancelled"
      | "available"
      | "used"
      | "posted"
      | "partial"
      | "reversed"
    kind: "advance" | "payment" | "refund"
    amount: string
    remaining: string
    planned_on: string
    last_on: string | null
    shipment: number | null
    job: string
    source: number | null
    source_number: string
    applicant: string
    reviewer: string
    reviewed_at: string | null
    late: boolean
  }
export type Order = Request & {
  reason: string
  evidence: string
  opinion: string
  cancelled_by: string
  cancelled_at: string | null
  cancellation: string
  refunds: { id: number; number: string; state: Request["state"]; amount: string }[]
  lines: {
    charge: number
    number: string
    job: string
    item: string
    invoice: string
    bill: number | null
    bill_number: string
    shipment: number | null
    amount: string
    due: string
    changed: boolean
  }[]
  moves: {
    remittance: number
    number: string
    kind: string
    paid_on: string
    actor: string
    reference: string
    evidence: string
    amount: string
    bank_amount: string
    bank_currency: string
    reversed: string
  }[]
}

export const stages = (t: T) => ({
  review: t("待复核", "In review"),
  approved: t("待登记", "Awaiting proof"),
  rejected: t("已拒绝", "Rejected"),
  cancelled: t("已撤回", "Withdrawn"),
  available: t("待抵扣", "Available"),
  used: t("已清分", "Fully applied"),
  posted: t("已登记", "Recorded"),
  partial: t("部分冲回", "Partly reversed"),
  reversed: t("已冲回", "Reversed"),
})

export function purpose(r: Request, t: T) {
  if (r.kind === "payment") return t("供应商付款", "Supplier payment")
  if (r.kind === "refund")
    return r.direction === "AP" ? t("退还客户", "Customer refund") : t("收回预付", "Supplier refund")
  return r.direction === "AP" ? t("供应商预付", "Prepayment") : t("客户预收", "Customer deposit")
}
export const choices = (t: T) => ({
  approve: t("批准申请", "Approve"),
  reject: t("拒绝申请", "Reject"),
  cancel: t("撤回申请", "Withdraw"),
  record: t("登记收付", "Record transfer"),
  refund: t("申请退回", "Request refund"),
})
export type Action = keyof ReturnType<typeof choices>
