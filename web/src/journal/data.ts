// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { T } from "../labels"
import { eventNames } from "../statements/data"

export type Action = "close" | "reopen" | "approve" | "reject" | "withdraw"
export type Brief = {
  id: number
  number: string
  operation: "close" | "reopen"
  state: "pending" | "approved" | "rejected" | "withdrawn"
  through: string
  after: string | null
  count: number
  inferred: number
  digest: string
}
export type Application = Brief & {
  version: number
  applicant: string
  reason: string
  reviewer: string
  comment: string
  created_at: string
  reviewed_at: string | null
  acknowledged: boolean
  previous: number | null
  target: number | null
  can_withdraw: boolean
  can_decide: boolean
}
export type Line = { account: string; debit: string; credit: string }
export type Book = {
  currency: string
  count: number
  debit: string
  credit: string
  accounts: (Line & { opening: string; closing: string })[]
}
export type JournalRow = {
  id: string
  day: string
  currency: string
  direction: "AR" | "AP"
  lines: Line[]
  event: string
  party: string
  number: string
  reference: string
  job: string
  shipment: number | null
  charge?: number
  item?: string
  bill?: number
  transfer?: string
  remittance?: number
  funds?: number
  correction?: string
  accrual?: number
  inferred: boolean
}
export type Report = {
  summary: Pick<Brief, "after" | "through" | "count" | "inferred" | "digest"> & {
    books: Book[]
    lines: number
  }
  active: Brief | null
  pending: Brief | null
  review: Application | null
  can_submit: boolean
  can_reopen: boolean
  blockers: {
    count: number
    items: {
      number: string
      bill: number | null
      opening?: number
      gateway?: number
      to: string
      party: string
      day: string
      event: string
    }[]
  } | null
  count: number
  page: number
  limit: number
  results: JournalRow[]
}
export const accountNames = (t: T): Record<string, string> => ({
  cash: t("收付资金", "Cash movements"),
  exchange: t("异币收付过渡", "Cross-currency clearing"),
  receivable: t("客户应收", "Receivables"),
  prepaid: t("供应商预付", "Supplier advances"),
  payable: t("供应商应付", "Payables"),
  deposit: t("客户预收", "Customer deposits"),
  accrued: t("待收单预提", "Accrued costs"),
  sale: t("服务收入", "Services billed"),
  cost: t("服务成本", "Service costs"),
  sales_tax: t("应收单列税额", "Tax on sales"),
  cost_tax: t("应付单列税额", "Tax on purchases"),
  pass: t("代收代付", "Pass-through"),
  prior: t("期初往来对应额", "Opening balance offset"),
})
export const events = (t: T): Record<string, string> => ({
  ...eventNames(t),
  accrued: t("成本预提", "Accrual"),
  cleared: t("收单解除", "Accrual cleared"),
  released: t("撤回预提", "Accrual released"),
})
export const state = (r: Brief, t: T) =>
  ({
    pending: t("待复核", "Pending review"),
    approved: t("已批准", "Approved"),
    rejected: t("已退回", "Rejected"),
    withdrawn: t("已撤回", "Withdrawn"),
  })[r.state]
export const kind = (r: Brief, t: T) =>
  r.operation === "close" ? t("锁账", "Close") : t("重开", "Reopen")
export const nextDay = (after: string) =>
  new Date(Date.parse(after + "T00:00:00Z") + 86400000).toISOString().slice(0, 10)
export const dates = (r: Pick<Brief, "after" | "through">, t: T) =>
  (r.after ? nextDay(r.after) : t("最早记录", "First entry")) + " → " + r.through
