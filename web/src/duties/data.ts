// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Page } from "../types"
import type { Person } from "../teamwork/data"
import type { T } from "../labels"

export const groups = (t: T) => ({
  direct: t("可交接", "Transferable"),
  queue: t("团队与受控任务", "Team or controlled"),
  source: t("原处办理", "At source"),
  review: t("独立复核", "Independent review"),
})
export const labels = (t: T) => ({
  job: t("在办单票", "Shipment"),
  air: t("航空订舱", "Air booking"),
  "notice-air": t("航班改期", "Flight change"),
  "notice-pod": t("签收回单", "Proof of delivery"),
  "notice-ocean": t("船期调整", "Sailing change"),
  task: t("一般任务", "Task"),
  rule: t("固定派单", "Milestone rule"),
  rfq: t("客户询价", "Customer enquiry"),
  sale: t("销售机会", "Opportunity"),
  offer: t("报价跟进", "Quote follow-up"),
  queue: t("分派任务", "Routed task"),
  customer: t("客户停用", "Inactive customer"),
  draft: t("账单草稿或退回", "Draft or returned bill"),
  bill: t("账单复核", "Bill review"),
  adjustment: t("账单更正", "Bill correction"),
  supplier: t("供应商贷项", "Supplier credit"),
  funds: t("资金申请", "Funding"),
  credit: t("授信申请", "Credit review"),
  feecheck: t("计费依据", "Billing basis"),
  period: t("账期申请", "Period control"),
  cutover: t("单票交接", "Cutover"),
  balance: t("期初往来", "Opening balance"),
  return: t("期初转回", "Opening return"),
})
export type Group = keyof ReturnType<typeof groups>
export type Kind = keyof ReturnType<typeof labels>
export type Owner = Person & { version: number }
export type Colleague = Owner & {
  counts: Record<Group, number>
  channels: Partial<Record<Kind, number>>
  tasks: number
  responsibility: number
  missing: number
  away: boolean
}
export type Roster = {
  people: Colleague[]
  zone: string
  day: string
  reviewers: { leads: number; finance: number }
}
export type Row = {
  id: number
  kind: Kind
  group: Group
  version: number
  number: string
  label: string
  to: string
  due: string | null
  late: boolean
  missing: boolean
  requires_change?: boolean
  reviewers: number | null
  team: number | null
  related: Record<string, string | number | boolean | null>
}
export type Book = Page<Row> & { member: Owner; day: string; counts: Partial<Record<Kind, number>> }
export type Candidate = Pick<
  Colleague,
  "id" | "name" | "role" | "username" | "version" | "tasks" | "away"
> & { before: number; after: number; same_role: boolean }
export type Proposal = {
  previous: Owner
  actor: Owner
  recipient: Candidate | null
  items: Row[]
  recommended: number | null
  day: string
  candidates: Candidate[]
  digest: string
}
export type Receipt = Pick<Proposal, "actor" | "previous"> & {
  recipient: Candidate
  number: string
  id: number
  created_at: string
  count: number
  reason: string
}
export type Copy = Receipt & Pick<Proposal, "items" | "recommended">
export const select = (items: Row[]) => items.map(({ id, kind, version }) => ({ id, kind, version }))
export const key = (r: Row) => r.kind + "." + r.id
export const handle = (m: Pick<Person, "name" | "username">) =>
  m.name === m.username ? "@" + m.username : m.name + " · @" + m.username
