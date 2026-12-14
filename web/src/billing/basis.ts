// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Page, Workspace } from "../types"
import type { T } from "../labels"

export type Side = "AR" | "AP"
export type Policy = Workspace["fee_policy"]
export const policies = (t: T) => ({
  warn: t("缺项仅提醒", "Advisory only"),
  ar: t("结案须核对应收", "Require AR at closeout"),
  both: t("结案须核对应收和应付", "Require AR and AP at closeout"),
})
export const explanations = (t: T) => ({
  waived: t("约定免收", "Fee waived by agreement"),
  internal: t("自营无外付", "Handled in-house"),
  direct: t("客户直付供应商", "Customer pays supplier directly"),
  combined: t("其他单票合并计费", "Billed on another shipment"),
})
export const phases = (t: T) => ({
  ...explanations(t),
  missing: t("未录费用", "No charge recorded"),
  stale: t("依据失效", "Basis out of date"),
  review: t("待复核", "Awaiting review"),
  estimated: t("仅有预估", "Estimated only"),
  mixed: t("部分已开账", "Partly billed"),
  posted: t("已开账", "Billed"),
})
export const reviews = (t: T) => ({
  pending: t("待复核", "Awaiting review"),
  approved: t("已通过", "Approved"),
  withdrawn: t("已撤回", "Withdrawn"),
  returned: t("已退回", "Returned"),
  revoked: t("已撤销", "Revoked"),
})
export const decisions = (t: T) => ({
  approve: t("通过依据", "Approve basis"),
  return: t("退回依据", "Return basis"),
  withdraw: t("撤回申请", "Withdraw request"),
  revoke: t("撤销依据", "Revoke approval"),
})
export const heading = (t: T, side: Side) =>
  side === "AR" ? t("应收", "Receivables") : t("应付", "Payables")
export type Reason = keyof ReturnType<typeof explanations>
export type Decision = keyof ReturnType<typeof decisions>
export type Anchor = {
  id: number
  bill: number
  number: string
  edition: number
  reference: string
  issue_on: string
  job: string
  shipment: number
  code: string
  item: string
  party: string
  currency: string
  amount: string
}
export type Choice = Anchor & { stamp: string }
export type Declaration = {
  id: number
  number: string
  version: number
  direction: Side
  kind: Reason
  state: keyof ReturnType<typeof reviews>
  source: Anchor | null
  reason: string
  evidence: string
  applicant: string
  mine: boolean
  created_at: string
  reviewer: string
  reviewed_at: string | null
  opinion: string
  revoked_at: string | null
  revoked_by: string
  revocation: string
}
export type Check = {
  state: keyof ReturnType<typeof phases>
  count: number
  estimates: number
  covered: boolean
  stale: boolean
  basis: number | null
}
export type Summary = { policy: Policy; missing: Side[]; required: Side[]; sides: Record<Side, Check> }
type Source = { name: string; to: string }
export type EvidenceLinks = {
  quote: Source | null
  differences: Array<{
    direction: Side
    item: string
    currency: string
    quoted: string
    recorded: string | null
    examples: Source[]
  }>
  purchases: Array<
    Source & {
      draw: string
      party: string
      currency: string
      changed: boolean
      expected: string
      actual: string | null
      variance: string | null
      label: [string, string]
    }
  >
  orders: Array<Source & { state: "review" | "approved" }>
  history: {
    days: number
    limit: number
    closed: number
    samples: Record<Side, number>
    total: number
    patterns: Array<{
      direction: Side
      item: string
      matches: number
      sample: number
      bills: number
      examples: Source[]
    }>
  }
}
export type File = Summary & {
  clues: EvidenceLinks
  shipment: number
  version: number
  number: string
  active: Declaration[]
  history: Page<Declaration>
}
