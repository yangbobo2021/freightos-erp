// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Vocabulary } from "../movement"
import type { Quote, Row, Mail, Page } from "../types"

export type Stage = "lead" | "qualified" | "offered" | "won" | "lost"
export const phases: Vocabulary = {
  all: ["全部", "All"],
  open: ["跟进中", "Open"],
  lead: ["初步线索", "Leads"],
  qualified: ["已核实", "Qualified"],
  offered: ["报价中", "Offers"],
  won: ["已成交", "Won"],
  lost: ["已流失", "Lost"],
  late: ["跟进逾期", "Overdue"],
  orphaned: ["待转派", "Unassigned"],
}
export const losses: Vocabulary = {
  price: ["价格差距", "Price"],
  capacity: ["舱位或运力", "Capacity"],
  timing: ["时效或班期", "Timing"],
  scope: ["服务范围", "Scope"],
  credit: ["账期或信用条件", "Payment terms"],
  postponed: ["计划搁置", "Postponed"],
  response: ["回复过慢", "Slow response"],
  other: ["其他", "Other"],
}
export const kinds: Vocabulary = {
  open: ["受理需求", "Recorded"],
  qualify: ["需求核实", "Qualified"],
  call: ["电话跟进", "Call"],
  visit: ["客户会面", "Meeting"],
  message: ["邮件或消息", "Correspondence"],
  note: ["更新需求", "Update"],
  handover: ["转交跟进", "Handover"],
  offer: ["关联报价", "Quote attached"],
  amend: ["报价调整", "Quote changed"],
  supplement: ["补充委托", "New evidence"],
  issued: ["登记出具", "Quote issued"],
  client_received: ["客户已收悉", "Receipt acknowledged"],
  client_follow: ["报价跟进", "Followed up"],
  client_accepted: ["客户接受", "Customer accepted"],
  client_change: ["要求改价", "Repricing requested"],
  client_declined: ["客户拒绝", "Customer declined"],
  approved: ["主管批准", "Approved"],
  rejected: ["退回报价", "Returned"],
  withdraw: ["报价作废", "Withdrawn"],
  convert: ["成交转单", "Converted"],
  sign: ["协议签约", "Agreement signed"],
  lost: ["记录流失", "Closed lost"],
  reopen: ["重新跟进", "Reopened"],
}
export type Terms = {
  id: number
  version: number
  number: string
  revision: number
  quota: number
  quota_version: number
  terms: string
  rate: number
  rate_version: number
  carrier: string
  mode: string
  origin: string
  destination: string
  category: string
  valid_until: string
}
export type Offer = Pick<
  Quote,
  | "id"
  | "number"
  | "version"
  | "mode"
  | "direction"
  | "category"
  | "carrier"
  | "origin"
  | "destination"
  | "equipment"
  | "quantity"
  | "valid_until"
  | "state"
  | "totals"
  | "source_changed"
>
type Resolution = {
  kind?: string
  number?: string
  id?: number
  reason?: string
  evidence?: string
  commitment?: string
  contract?: Terms
  quote?: Offer
}
type Facts = {
  owner?: number
  commitment?: string
  requirement?: string
  next_step?: string
  next_on?: string
  phase?: string
}
type Activity = {
  id: number
  kind: string
  evidence: string
  actor: string
  at: string
  before: Facts
  after: Facts
  facts: { quote?: Offer; outcome?: Resolution; ended?: Offer[]; offers?: Offer[] }
}
export interface Deal extends Row {
  title: string
  customer: number
  customer_name: string
  owner: number
  owner_name: string
  can_follow: boolean
  requirement: string
  commitment: string
  source: string
  mode: string
  target_on: string | null
  next_step: string
  next_on: string
  phase: Stage
  enquiry: number | null
  offers_open: number
  closed_at: string | null
  outcome: Resolution
}
export type History = { events: Activity[]; earlier: number | null }
export type Detail = Deal &
  History & { offers: Offer[]; mail?: Pick<Mail, "id" | "number" | "version" | "state" | "fields"> }
export type List = Page<Deal> & { stats: Record<string, number | null>; as_of: string }
export type Purpose = "new" | "loss" | "sign" | "follow" | "attach" | "qualify" | "reopen"
export type Request = { kind: Purpose; item?: Detail; client?: number; source?: number }
export const remaining = (item?: Detail) =>
  item?.offers.filter((q) => !["won", "void"].includes(q.state)) || []
export const isOpen = (r: Deal) => !r.closed_at
