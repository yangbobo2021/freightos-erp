// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Vocabulary } from "../movement"
import type { Offer } from "../sales/data"
import type { Lang, Role } from "../types"

export const scopeWords: Vocabulary = {
  all: ["全部询价", "All enquiries"],
  open: ["在办", "Open"],
  mine: ["我负责", "Mine"],
  unowned: ["待分派", "To assign"],
  soon: ["即将超时", "Due soon"],
  late: ["已超时", "Overdue"],
  today: ["今天收到", "Received today"],
  no_reply: ["未首响", "No response"],
  no_quote: ["未首次报价", "Not quoted"],
  closed: ["已结案", "Closed"],
  issued: ["已出具", "Issued"],
  due: ["今天或之前到期", "Due by today"],
  reply_late: ["首响超时", "First reply late"],
  quote_late: ["报价超时", "Initial quote late"],
}

export const stages: Vocabulary = {
  review: ["待核对", "Verify request"],
  supplement: ["补件待核对", "Review changes"],
  waiting: ["待客户补充", "Awaiting details"],
  source: ["待询运价", "Source rates"],
  buying: ["待供应商回价", "Awaiting supplier"],
  price: ["待报价", "Prepare quote"],
  approval: ["待审批", "In review"],
  revise: ["待改报", "Reprice"],
  release: ["待出具", "Ready to issue"],
  feedback: ["待客户反馈", "Awaiting feedback"],
  accepted: ["接受待转单", "Ready to convert"],
  declined: ["客户拒绝待跟进", "Follow up refusal"],
  expired: ["报价过期待跟进", "Review expired offer"],
  won: ["已成交转单", "Converted"],
  contract: ["协议签约", "Contract signed"],
  lost: ["已流失", "Lost"],
  archived: ["已归档", "Archived"],
}
export const channels: Vocabulary = {
  portal: ["客户门户", "Portal"],
  desk: ["员工录入", "Desk"],
  mail: ["邮件导入", "Email"],
  studio: ["智能作业台", "AI workbench"],
}
export const regions: Vocabulary = {
  asia: ["亚洲", "Asia"],
  europe: ["欧洲", "Europe"],
  oceania: ["大洋洲", "Oceania"],
  africa: ["非洲", "Africa"],
  americas: ["美洲", "Americas"],
}
export const groups: Vocabulary = {
  owner: ["负责人", "Owner"],
  customer: ["客户", "Customer"],
  mode: ["运输方式", "Mode"],
  lane: ["航线", "Lane"],
  channel: ["来件渠道", "Channel"],
  week: ["收件周", "Week received"],
  loss: ["流失原因", "Loss reason"],
}
export const clocks: Vocabulary = {
  reply: ["首响", "First response"],
  price: ["首次报价", "Initial quote"],
  supplier: ["供应商回价", "Supplier price"],
  sale: ["机会跟进", "Sales follow-up"],
  follow: ["下次联系", "Next contact"],
  feedback: ["客户跟进", "Feedback"],
  revision: ["改报", "Repricing"],
  validity: ["报价有效期", "Offer expiry"],
}
export const urgency: Vocabulary = {
  none: ["无时限", "No deadline"],
  soon: ["即将超时", "Due soon"],
  late: ["超时", "Overdue"],
  on_time: ["时限内", "On track"],
}
export const sources: Vocabulary = {
  external: ["外部联络登记", "Contact log"],
  portal: ["门户追问", "Portal question"],
  quote: ["出具报价", "Quote issued"],
}
export const actions: Vocabulary = {
  assign: ["分派询价", "Assign enquiry"],
  contact: ["登记跟进", "Log follow-up"],
  promise: ["调整报价承诺", "Change quote deadline"],
  loss: ["登记流失", "Record loss"],
  reopen: ["重新跟进", "Reopen enquiry"],
  source: ["登记供应商询价", "Log supplier request"],
  bid: ["登记回价", "Record supplier reply"],
  withdraw: ["撤回供应商方案", "Withdraw supplier option"],
  select: ["用回价起草报价", "Quote from bid"],
  attach: ["上传回价原件", "Attach supplier evidence"],
}
export const events: Vocabulary = {
  ...actions,
  deadline: actions.promise,
  response: ["回复客户", "Customer response"],
  clarify: ["追问缺项", "Clarification"],
  note: ["内部备注", "Internal note"],
  follow: ["跟进客户", "Follow-up"],
  lost: ["流失", "Lost"],
  supplier_request: ["供应商询价", "Supplier RFQ"],
  supplier_reply: ["供应商答复", "Supplier reply"],
  withdraw_bid: ["撤回回价", "Withdrawn"],
  supplier_file: ["回价原件", "Bid evidence"],
}
export const statuses: Vocabulary = {
  pending: ["待回价", "Pending"],
  priced: ["已回价", "Priced"],
  declined: ["拒绝报价", "Declined"],
  withdrawn: ["已撤回", "Withdrawn"],
  superseded: ["需求已变更", "Requirements changed"],
  expired: ["回价失效", "Expired rate"],
  late: ["超出交付期限", "Delivery too late"],
  closed: ["询价已结案", "Enquiry closed"],
  inactive: ["客户已停用", "Inactive client"],
  unavailable: ["无法核实到达日期", "Unknown arrival"],
  cost: ["同组最低", "Lowest in group"],
  speed: ["同组最快", "Fastest in group"],
}
export const decision: Vocabulary = {
  issued: ["已出具", "Issued"],
  received: ["客户收悉", "Received"],
  accepted: ["客户接受", "Accepted"],
  change: ["要求改价", "Change requested"],
  declined: ["已拒绝", "Declined"],
}
export type Member = { id: number; name: string; role: Role; same: number; load: number }
export type Route = { mode: string; direction: string; owner: number }
export type Policy = {
  version: number
  reply_minutes: number
  price_minutes: number
  warning_minutes: number
  routes: Route[]
  staff: Member[]
}
export type Entry = {
  responsibility?: import("../ownership/data").Summary
  action_due?: string | null
  id: number
  number: string
  subject: string
  customer: number | null
  customer_name: string
  sender: string
  version: number
  edition: number
  channel: string
  received_at: string
  stage: string
  active: boolean
  owner: number | null
  owner_name: string
  owner_missing?: boolean
  mode: string
  direction: string
  origin: string
  destination: string
  due: string | null
  clock: string | null
  urgency: string
  next_step: [string, string]
  reply_due: string | null
  price_due: string | null
  initial_due: string | null
  first_at: string | null
  first_via: string | null
  issued_at: string | null
  shipment: { id: number; number: string } | null
  loss?: string
  opportunity?: number | null
  quotes?: number
}
export type Measure = {
  met: number
  late: number
  missed: number
  pending: number
  unknown: number
  unrecorded: number
  recorded: number
  eligible: number
  on_time: number | null
}
export type Totals = {
  total: number
  won: number
  lost: number
  open: number
  contract: number
  archived: number
  accepted: number
  feedback: number
  unowned: number
  overdue: number
  win_rate: number | null
  avg_minutes: number | null
  reply: Measure
  quote: Measure
  promise: Measure
  losses: Record<string, number>
  quoted: Record<string, string>
  lost_with_quote: number
}
export type Review = {
  win_rate_basis: [string, string]
  by: string
  pattern: string
  group_count: number
  all_groups: number
  group_page: number
  group_size: number
  totals: Totals
  groups: (Totals & { key: string; title: string })[]
}
export type Listing = {
  count: number
  results: Entry[]
  counts: Record<string, number>
  stages: Record<string, number>
  page: number
  size: number
  zone: string
  as_of: string
  review: Review | null
}
export type Extra = { item: string; basis: string; buy: string }
export type Terms = {
  currency: string
  carrier: string
  rate_basis: string
  buy: string
  minimum_buy: string
  divisor: number
  increment: string
  valid_until: string
  transit_days: number
  conditions: string
  units: string
  base: string
  total: string
  extras: Extra[]
}
export type Bid = {
  id: number
  number: string
  supplier: string
  edition: number
  status: string
  service: string
  channel: string
  due_at: string
  asked: string
  responded_at?: string
  request_proof: string
  withdrawn: string
  response_proof: string
  block: string | null
  arrival: string | null
  tags: string[]
  comparable: number
  terms: Partial<Terms>
  documents: { id: number; filename: string; checksum: string }[]
  used: { id: number; number: string; state: string }[]
}
export type TermsOffer = Offer & {
  decision: string | null
  issued_at: string | null
  approval: string | null
  accepted_at: string | null
  follow_on: string | null
  revision_needed: boolean
  predecessor: number | null
}
export type Dossier = Entry & {
  stage_meaning: [string, string]
  zone: string
  as_of: string
  fields: Record<string, string>
  missing: string[]
  conflicts: string[]
  reviewed: boolean
  portal: boolean
  attachment_count: number
  draft: Partial<Record<Lang, string>>
  entry_blocks?: Partial<Record<"supplier" | "rates" | "select" | "compare" | "reply", [string, string]>>
  supplier_draft?: Partial<Record<Lang, string>>
  questions: { message: string; answered_id: number | null; created_at: string; id: number }[]
  replies: { id: number; subject: string; created_at: string; edition: number }[]
  basis?: string
  me?: number
  customer_active?: boolean
  rule?: { legacy?: boolean; version: number; assigned: number | null; matched: Route | null }
  sales_number?: string
  opportunity_version?: number
  follow_on?: string
  next_at?: string
  follow?: string
  staff?: Member[]
  offers?: TermsOffer[]
  bids?: Bid[]
  alternatives?: { id: number; version: number }[]
  events?: {
    id: number
    actor: string
    kind: string
    evidence: string
    at: string
    details: Record<string, string | number | null>
  }[]
}
export type Cmd =
  | "assign"
  | "contact"
  | "promise"
  | "loss"
  | "reopen"
  | "source"
  | "bid"
  | "select"
  | "attach"
  | "withdraw"
export type Selection = { action: Cmd; bid?: Bid; claim?: boolean; kind?: string }
export type Show = (selection: Selection) => void
export type SetFilters = (values: Record<string, string>) => void
