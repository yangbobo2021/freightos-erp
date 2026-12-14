// SPDX-FileCopyrightText: 2026 yangbobo2021
import { type T, finance, ops, stages } from "../labels"
import { stageName } from "../movement"
import type { Role, PriorJob } from "../types"

export type Kind = "balances" | "shipments"
export type Status = "pending" | "approved" | "rejected" | "withdrawn"
export type Vote = "approve" | "reject" | "withdraw"
export type Decision = Vote | "request-return"
export type Side = "AR" | "AP"
export type Mark = {
  id: number
  number: string
  version: number
  state: Status
  created_at: string
  preparer: string
  reviewer: string
  decided_at: string | null
  comment: string
  can_decide: boolean
  can_withdraw: boolean
}
export type Adjustment = Mark & {
  line: number
  row: number
  digest: string
  reason: string
  effective_on: string
}
type Amounts = {
  original: string
  settled: string
  credits: string
  balance: string
  currency: string
  direction: Side
}
type Common = { row: number; external: string; party_number: string; party: string; customer: number }
export type Balance = Common &
  Amounts & { job_reference: string; item: string; invoice: string; issued_on: string; due_on: string }
type LineCount = {
  jobs: number
  masters: number
  boxes: number
  cargo: number
  events: number
  legs: number
  packages: number
  weight: string
  missing: number
  unassigned: number
  followups: number
}
type Master = {
  row?: number
  number?: string
  master?: string
  mbl?: string
  carrier: string
  vessel: string
  voyage: string
  etd: string
  eta: string
  cutoff?: string
  notes?: string
}
export type EventRow = { row: number; stage: string; occurred_on: string; evidence: string }
type Leg = {
  row: number
  sequence: number
  mode: string
  carrier: string
  service: string
  reference?: string
  origin: string
  destination: string
  depart_at: string
  arrive_at: string
  departed_at?: string
  arrived_at?: string
  dispatch_evidence?: string
  arrival_evidence?: string
}
type Goods = {
  row: number
  goods: string
  packages: number
  package_type: string
  category: string
  weight: string
  volume: string
  country: string
  sku?: string
  hs_code?: string
  lot?: string
  serial?: string
  net?: string
  marks?: string
  currency?: string
  value?: string
  planned_unit?: number
  temp_min?: string
  temp_max?: string
  clearance_ref?: string
  notes?: string
}
export type Job = Common & {
  opened_on: string
  origin: string
  destination: string
  mode: string
  direction: string
  category: string
  equipment: string
  quantity: number
  stage: string
  master: Master | null
  existing: Master | null
  booking?: string
  direct: boolean
  hbl?: string
  reference?: string
  shipper?: string
  consignee?: string
  goods?: string
  packages?: number
  weight?: string
  volume?: string
  incoterm?: string
  ready_on?: string
  assignee: string
  followup?: string
  due_on?: string
  notes?: string
  events: EventRow[]
  boxes: { row: number; code: string; seal?: string }[]
  legs: Leg[]
  cargo: Goods[]
}
export type Line = Balance | Job
export type FeeLink = {
  prior_job?: PriorJob | null
  line: number
  charge: number | null
  number: string
  state: string
  active: boolean
  held: boolean
  charge_version: number | null
  remaining: string | null
}
export type JobLink = {
  shipment: number
  number: string
  stage: string
  version: number
  master: number | null
  master_number: string
  followup: number | null
  task: string
  completed: boolean
}
export type BalanceCount = { count: number; totals: (Amounts & { count: number })[] }
export type JobCount = LineCount & {
  count: number
  zone: string
  totals: (LineCount & { mode: string; direction: string })[]
}
export type Summary = BalanceCount | JobCount
export type Source = {
  kind: Kind
  system: string
  checksum: string
  digest: string
  source_name: string
  summary: Summary
  cutoff: string
  evidence: string
}
export type Issue = { sheet?: string; row: number; message: string }
export type Preview = Source & { errors: Issue[]; invalid: number; ticket: string; rows: Line[] }
export type Request = Mark & Source
export type Batch = Request & {
  rows: Line[]
  links: Record<string, FeeLink | JobLink>
  controls: Record<string, string>
  adjustments?: Adjustment[]
}
export type Intent = { action: Decision; revision?: Adjustment; line?: Balance; fee?: FeeLink }
export const states = (t: T): Record<Status, string> => ({
  pending: t("待复核", "Pending review"),
  approved: t("已批准", "Approved"),
  rejected: t("已退回", "Sent back"),
  withdrawn: t("已撤回", "Withdrawn"),
})
export const actionTitle = (t: T): Record<Decision, string> => ({
  approve: t("批准交接", "Approve cutover"),
  reject: t("退回", "Send back"),
  withdraw: t("撤回", "Withdraw"),
  "request-return": t("申请转回", "Request return"),
})
export const pageTitle = (kind: Kind, t: T) =>
  kind === "balances" ? t("期初往来", "Opening balances") : t("在办单票交接", "Shipment cutover")
export const resource = (kind: Kind) => "opening-" + kind
export const href = (kind: Kind, id?: number | "new") => "/" + resource(kind) + (id ? "/" + id : "")
export const writable = (kind: Kind, role: Role) => (kind === "balances" ? finance : ops).includes(role)
export const lineTag = (n: number, t: T) => t("第 " + n + " 行", "Row " + n)
export const position = (j: Job, t: T, stage = j.stage) =>
  stageName(t, stage, {
    mode: j.mode,
    direction: j.direction,
    requires_boxes: /^\d\d/.test(j.equipment),
  }) || (stages[stage] ? t(...stages[stage]) : stage)
export const side = (v: Side, t: T) => (v === "AR" ? t("应收", "Receivable") : t("应付", "Payable"))
export const sheets = (t: T): Record<string, string> => ({
  jobs: t("单票", "jobs"),
  masters: t("主单", "masters"),
  cargo: t("货物", "cargo"),
  events: t("节点", "events"),
  boxes: t("货柜", "boxes"),
  legs: t("分段", "legs"),
})
export const controls = (s: Summary, t: T): [string, string, string][] =>
  "jobs" in s
    ? [
        ["jobs", t("单票数", "Shipments"), String(s.jobs)],
        ["masters", t("新主单数", "New masters"), String(s.masters)],
        ["boxes", t("柜数", "Containers"), String(s.boxes)],
        ["packages", t("总件数", "Total pieces"), String(s.packages)],
        ["weight", t("总毛重 kg", "Gross kg"), s.weight],
      ]
    : s.totals.map((v) => [
        v.direction + ":" + v.currency,
        side(v.direction, t) + " · " + v.currency,
        v.balance,
      ])

// Reconcile the exact decimal text, even beyond JavaScript's safe integer range.
export const milli = (x: string) => {
  if (!/^[0-9]{1,18}(?:\.[0-9]{1,3})?$/.test(x)) return null
  const [whole, part = ""] = x.split(".")
  return BigInt(whole + part.padEnd(3, "0"))
}
export const matches = (s: Summary, data: Record<string, string>, t: T) =>
  controls(s, t).every(([key, , value]) => milli(value) === milli(data[key] || ""))
