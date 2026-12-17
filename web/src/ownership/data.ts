// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Role } from "../types"
import type { T } from "../labels"

export type Phrase = [string, string]
export type Person = { id: number; name: string; role: Role; version: number }
export type Capacity = "dispatch" | "handle" | "review"
export type Pending = {
  id: number
  channel: "direct" | "team"
  sender: number
  recipient: number
  name: string
  at: string
  respond_by: string
  state: string
  late: boolean
}
export type Offer = Pending & {
  reason: string
  sender_name: string
  decided_by: number | null
  decided_at: string | null
  seconds: number
  evidence: string
}
export type Summary = {
  id: number | null
  resource: string
  target: number
  member: number
  name: string
  role: Role
  capacity: Capacity
  reason: string
  since: string | null
  phase_at: string | null
  due: string | null
  dispatch_by: string | null
  late: boolean
  partial: boolean
  to: string
  pending: Pending | null
  escalation: Person | null
}
export type Subject = {
  resource: string
  target: number
  number: string
  subject: string
  stage: string
  stage_label: Phrase
  current_stage?: string
  current_stage_label?: Phrase
  label: Phrase
  shipment_number: string
  seconds: number
  partial: boolean
  to: string
  id: number
  expected: string
}
export type Item = Summary &
  Subject & {
    shipment: number | null
    version: number
    path: string
    source_due: string | null
    target_at: string
    waiting: string
    waiting_label: Phrase
    responsible_seconds: number
    since: string
    phase_at: string
    due: string
  }
export type List = {
  results: Item[]
  count: number
  counts: Record<string, number>
  page: number
  size: number
  as_of: string
  zone: string
  types: { resource: string; label: Phrase; count: number }[]
}
export type Interval = {
  id: number
  name: string
  capacity: Capacity
  reason: string
  stage: string
  stage_label: Phrase
  phase: string
  phase_at: string
  start: string
  end: string | null
  expected: string
  due: string
  dispatch_by: string | null
  source_due: string | null
  seconds: number
  late_seconds: number
  partial: boolean
  waiting: string
  waiting_label: Phrase
  actor_name: string
  operation: string | null
  note: string
  end_reason: string
}
export type Command = "propose" | "accept" | "decline" | "withdraw" | "wait" | "resume" | "take"
export type Detail = {
  item: Item
  ended: string | null
  recheck_offer: boolean
  actions: Command[]
  candidates: Person[]
  basis: string
  zone: string
  as_of: string
  history: Interval[]
  offers: Offer[]
}
export type Roster = {
  primary: number
  alternate: number | null
  version: number
  dispatch_minutes: number
  follow_minutes: number
  leads: Person[]
}
type Times = {
  seconds: number
  waiting_seconds: number
  dispatch_seconds: number
  dispatch_late_seconds: number
  handover_seconds: number
  handover_late_seconds: number
  late_requests: number
  requests: number
  changes: number
  late_seconds: number
}
export type Totals = Times & {
  measured: number
  mean_seconds: number | null
  p90_seconds: number | null
  count: number
  open: number
  ended: number
  partial: number
  late: number
}
export type Group = Totals & { resource: string; label: Phrase; stage: string; stage_label: Phrase }
export type Example = Subject &
  Times & { phase: string; owner: string; start: string; end: string | null; late: boolean }
export type Report = {
  totals: Partial<Totals>
  order: "late_seconds" | "handover_late_seconds" | "dispatch_late_seconds"
  groups: Group[]
  results: Example[]
  page: number
  size: number
  count: number
  as_of: string
  zone: string
}

export const capacities: Record<Capacity, Phrase> = {
  handle: ["经办", "Handler"],
  dispatch: ["负责分派", "Dispatcher"],
  review: ["负责复核", "Reviewer"],
}
export const commands: Record<Command, Phrase> = {
  propose: ["发起交接", "Offer handover"],
  accept: ["确认接手", "Accept work"],
  decline: ["退回交接", "Decline"],
  withdraw: ["撤回交接", "Withdraw offer"],
  wait: ["登记等待", "Start waiting"],
  resume: ["结束等待", "Resume"],
  take: ["本人接手", "Take ownership"],
}
export const causes: Record<string, Phrase> = {
  accepted: ["已确认接手", "Accepted handover"],
  source: ["按业务分工", "Source assignment"],
  unassigned: ["尚待分派", "Handler needed"],
  ineligible: ["原岗位不再适用", "Previous assignee no longer eligible"],
  review: ["独立复核", "Independent review"],
  review_gap: ["需另安排合格复核人", "Independent reviewer needed"],
}
export const states: Record<string, Phrase> = {
  pending: ["待接手", "Pending"],
  accepted: ["已接手", "Accepted"],
  declined: ["已退回", "Declined"],
  withdrawn: ["已撤回", "Withdrawn"],
  superseded: ["业务已变化", "Source changed"],
  ineligible: ["岗位已变化", "Role changed"],
}

export function elapsed(t: T, seconds: number) {
  const n = Math.max(0, Math.round(seconds))
  if (n < 60) return n + t(" 秒", "s")
  const days = Math.floor(n / 86400),
    hours = Math.floor(n / 3600) % 24,
    minutes = Math.floor(n / 60) % 60
  return [
    days && days + t(" 天", "d"),
    hours && hours + t(" 小时", "h"),
    (!days || !hours) && minutes && minutes + t(" 分钟", "m"),
  ]
    .filter(Boolean)
    .join(" ")
}
export function words(t: T, phrase: string) {
  const at = phrase.indexOf("|")
  return at >= 0 ? t(phrase.slice(0, at), phrase.slice(at + 1)) : phrase
}
export function owner(t: T, x: Summary) {
  return x.name + " · " + t(...capacities[x.capacity])
}
export const root = "/responsibilities"
